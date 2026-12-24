// Runs the receive paths over a hand-written or generated trace, so that they can be
// compared with a second implementation.
//
//   replay_trace TRACE TREE RECEIVER [RECEIVER ...]
//   replay_trace TRACE holes
//
// The first form prints the delivery time of every packet. TREE is a release tree in the text form
// read by the simulator, or "none". The second form prints the holes with their features.
//
// Trace lines:
//   packet BYTES FATE SEGMENT_NUMBER
//   block DECODED_US FATE MCS COUNT:OFFSET:BYTES ... [notice COUNT ...]
//   event TIME_US KIND PROCESS BLOCK NEW_DATA
//   quality TIME_US SNR_DB
// Fates and event kinds use the numbers of downlink_records.hpp. A receiver is written as in a
// settings file, for example "pdcp_reordering 10".
#include <cstdio>
#include <exception>
#include <fstream>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "../receive_paths.hpp"
#include "../run_settings.hpp"

namespace {

synnetqos::UserRecord read_trace(const std::string& path) {
    std::ifstream file(path);
    if (!file) {
        throw std::runtime_error("Cannot open the trace " + path);
    }
    synnetqos::UserRecord user;
    std::string line;
    while (std::getline(file, line)) {
        std::istringstream words(line);
        std::string kind;
        if (!(words >> kind)) {
            continue;
        }
        if (kind == "packet") {
            synnetqos::Packet packet;
            int fate = 0;
            words >> packet.bytes >> fate >> packet.segment_number;
            packet.fate = static_cast<synnetqos::Fate>(fate);
            user.packets.push_back(packet);
        } else if (kind == "block") {
            synnetqos::TransportBlock block;
            int fate = 0;
            words >> block.decoded_us >> fate >> block.mcs;
            block.fate = static_cast<synnetqos::Fate>(fate);
            std::string word;
            bool notice = false;
            while (words >> word) {
                if (word == "notice") {
                    notice = true;
                } else if (notice) {
                    block.discard_notice.push_back(std::stoi(word));
                } else {
                    synnetqos::Segment segment;
                    if (std::sscanf(word.c_str(), "%d:%d:%d", &segment.count, &segment.offset, &segment.bytes) != 3) {
                        throw std::runtime_error("Unreadable segment '" + word + "'");
                    }
                    block.segments.push_back(segment);
                }
            }
            user.blocks.push_back(block);
        } else if (kind == "event") {
            synnetqos::UserEvent event;
            int event_kind = 0;
            int new_data = 0;
            words >> event.time_us >> event_kind >> event.process >> event.block >> new_data;
            event.kind = static_cast<synnetqos::UserEventKind>(event_kind);
            event.new_data = new_data != 0;
            user.events.push_back(event);
        } else if (kind == "quality") {
            int64_t time = 0;
            float snr_db = 0.0F;
            words >> time >> snr_db;
            user.channel_quality_db.emplace_back(time, snr_db);
        } else {
            throw std::runtime_error("Unknown trace line '" + line + "'");
        }
    }
    return user;
}

void print_holes(const synnetqos::UserRecord& user, const std::vector<synnetqos::PacketArrival>& arrivals) {
    std::printf(
        "detected_us,first_count,missing_packets,pending_processes,most_grants,oldest_pending_ms,"
        "silence_before_ms,recent_holes,quality_offset_db,last_mcs\n");
    for (const synnetqos::Hole& hole : synnetqos::find_holes(user, arrivals, false)) {
        std::printf("%lld,%d", static_cast<long long>(hole.detected_us), hole.first_count);
        for (const double value : synnetqos::hole_features(hole)) {
            std::printf(",%.6f", value);
        }
        std::printf("\n");
    }
}

void print_deliveries(const synnetqos::UserRecord& user, const std::vector<synnetqos::PacketArrival>& arrivals,
                      const synnetqos::ReleaseTree& tree, const std::vector<std::string>& receivers) {
    std::printf("receiver,count,delivered_us,holds,expiries,recovery_wait_us,radio_loss_wait_us,discard_wait_us\n");
    for (const std::string& receiver : receivers) {
        const auto outcome =
            synnetqos::run_receiver(synnetqos::parse_receiver(receiver), user, arrivals, tree, 0, INT64_MAX / 4);
        for (size_t count = 0; count < outcome.delivered_us.size(); ++count) {
            std::printf("%s,%zu,%lld,%lld,%lld,%lld,%lld,%lld\n", receiver.c_str(), count,
                        static_cast<long long>(outcome.delivered_us[count]), static_cast<long long>(outcome.holds),
                        static_cast<long long>(outcome.expiries), static_cast<long long>(outcome.held_us[0]),
                        static_cast<long long>(outcome.held_us[1]), static_cast<long long>(outcome.held_us[2]));
        }
    }
}

}  // namespace

int main(int argc, char** argv) {
    const std::vector<std::string> words(argv + 1, argv + argc);
    if (words.size() < 2 || (words.size() == 2 && words[1] != "holes")) {
        std::cerr << "Usage: replay_trace TRACE TREE RECEIVER [RECEIVER ...]\n       replay_trace TRACE holes\n";
        return 2;
    }
    try {
        const synnetqos::UserRecord user = read_trace(words[0]);
        const auto arrivals = synnetqos::reassemble_nr(user, 40000);
        if (words.size() == 2) {
            print_holes(user, arrivals);
        } else {
            const auto tree = words[1] == "none" ? synnetqos::ReleaseTree{} : synnetqos::read_release_tree(words[1]);
            print_deliveries(user, arrivals, tree, {words.begin() + 2, words.end()});
        }
    } catch (const std::exception& error) {
        std::cerr << "replay_trace: " << error.what() << "\n";
        return 1;
    }
    return 0;
}
