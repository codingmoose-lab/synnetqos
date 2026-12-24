#include "run_report.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <map>
#include <stdexcept>

namespace synnetqos {

namespace {

std::FILE* open_table(const std::string& directory, const std::string& name, const std::string& header) {
    const std::string path = directory + "/" + name;
    std::FILE* file = std::fopen(path.c_str(), "w");
    if (file == nullptr) {
        throw std::runtime_error("Cannot write " + path);
    }
    std::fprintf(file, "%s\n", header.c_str());
    return file;
}

const char* fate_name(Fate fate) {
    switch (fate) {
        case Fate::kArrived: return "arrived";
        case Fate::kHarqExhausted: return "harq_exhausted";
        case Fate::kNackReadAsAck: return "nack_read_as_ack";
        case Fate::kMissedGrantAsAck: return "missed_grant_read_as_ack";
        case Fate::kDiscarded: return "discarded";
        case Fate::kUnfinished: return "unfinished";
    }
    return "";
}

bool on_radio(Fate fate) {
    return fate == Fate::kHarqExhausted || fate == Fate::kNackReadAsAck || fate == Fate::kMissedGrantAsAck;
}

// Smallest delay that covers the given share of all frames. Lost frames count as infinite.
void print_quantile(std::FILE* file, const std::vector<double>& sorted, double share) {
    if (!sorted.empty()) {
        const auto rank = static_cast<size_t>(std::ceil(share * static_cast<double>(sorted.size())));
        const double value = sorted[std::min(sorted.size() - 1, rank == 0 ? 0 : rank - 1)];
        if (std::isfinite(value)) {
            std::fprintf(file, ",%.3f", value);
            return;
        }
    }
    std::fprintf(file, ",");
}

// Time at which the last packet of every frame was decoded, kNever if one of them never arrived.
std::vector<int64_t> frame_decoding_times(const UserRecord& user) {
    std::vector<int64_t> times;
    times.reserve(user.frames.size());
    for (const Frame& frame : user.frames) {
        int64_t last = 0;
        for (int32_t i = frame.first_count; i < frame.first_count + frame.packets; ++i) {
            const int64_t complete = user.packets[i].complete_us;
            last = complete == kNever || last == kNever ? kNever : std::max(last, complete);
        }
        times.push_back(last);
    }
    return times;
}

}  // namespace

FrameCounts count_frames(const UserRecord& user, const ReceiverOutcome& outcome, int64_t budget_us, int64_t from,
                         int64_t until, std::vector<double>* delays_ms) {
    FrameCounts counts;
    for (const Frame& frame : user.frames) {
        if (frame.arrival_us < from || frame.arrival_us >= until) {
            continue;
        }
        ++counts.frames;
        bool lost = false;
        bool dropped = false;
        bool unfinished = false;
        bool refused = false;
        int64_t decoded = 0;
        int64_t delivered = 0;
        for (int32_t i = frame.first_count; i < frame.first_count + frame.packets; ++i) {
            const Packet& packet = user.packets[i];
            lost |= on_radio(packet.fate);
            dropped |= packet.fate == Fate::kDiscarded;
            unfinished |= packet.fate == Fate::kUnfinished;
            refused |= outcome.delivered_us[i] == kNever;
            decoded = std::max(decoded, packet.complete_us);
            delivered = std::max(delivered, outcome.delivered_us[i]);
        }
        const int64_t deadline = frame.arrival_us + budget_us;
        if (lost) {
            ++counts.lost_on_radio;
        } else if (dropped) {
            ++counts.discarded;
        } else if (unfinished || decoded > deadline) {
            ++counts.late_on_radio;
        } else if (refused) {
            ++counts.given_up;
        } else if (delivered > deadline) {
            ++counts.held;
        } else {
            ++counts.on_time;
        }
        if (delays_ms != nullptr) {
            delays_ms->push_back(refused ? std::numeric_limits<double>::infinity()
                                         : static_cast<double>(delivered - frame.arrival_us) / 1000.0);
        }
    }
    return counts;
}

OutputTables::OutputTables(const std::string& directory, bool holes, bool deliveries, bool silences) {
    users_ = open_table(directory, "users.csv",
                        "scenario,seed,user,mean_snr_db,distance_m,line_of_sight,packets,packets_arrived,"
                        "harq_exhausted,nack_read_as_ack,missed_grant_read_as_ack,discarded,first_transmissions,"
                        "failed_first_transmissions,missed_grants,resource_blocks,cell_resource_use");
    receivers_ = open_table(directory, "receivers.csv",
                            "scenario,seed,user,receiver,timer_ms,frames,on_time,lost_on_radio,discarded,late_on_radio,"
                            "given_up,held,packets_delivered,packets_given_up,packets_out_of_order,holds,expiries,"
                            "early_releases,recovery_wait_ms,radio_loss_wait_ms,discard_wait_ms,measured_ms,"
                            "delay_p50_ms,delay_p95_ms,delay_p99_ms");
    if (holes) {
        holes_ =
            open_table(directory, "holes.csv",
                       "scenario,seed,user,detected_us,first_count,frame,missing_packets,pending_processes,most_grants,"
                       "oldest_pending_ms,silence_before_ms,recent_holes,quality_offset_db,last_mcs,fate,"
                       "frame_decoded_on_time,next_deadline_ms,recovery_ms");
    }
    if (deliveries) {
        deliveries_ = open_table(directory, "deliveries.csv",
                                 "scenario,seed,user,receiver,timer_ms,count,frame,bytes,arrival_us,decoded_us,"
                                 "delivered_us,fate");
    }
    if (silences) {
        silences_ = open_table(directory, "silences.csv", "scenario,seed,user,receiver,timer_ms,silence_us,times");
    }
}

OutputTables::~OutputTables() {
    for (std::FILE* file : {users_, receivers_, holes_, deliveries_, silences_}) {
        if (file != nullptr) {
            std::fclose(file);
        }
    }
}

void OutputTables::add(const RunSettings& run, const CellRecord& cell, const ReleaseTree& tree) {
    const char* scenario = run.scenario.c_str();
    const auto seed = static_cast<unsigned long long>(run.seed);
    const int64_t from = cell.measured_from_us;
    const int64_t until = cell.measured_until_us;
    const double measured_ms = static_cast<double>(until - from) / 1000.0;
    const int64_t budget_us = std::llround(run.cell.delay_budget_ms * 1000.0);

    for (size_t u = 0; u < cell.users.size(); ++u) {
        const UserRecord& user = cell.users[u];
        const int number = static_cast<int>(u);
        std::array<int64_t, 6> fates{};
        int64_t packets = 0;
        for (const Packet& packet : user.packets) {
            if (packet.arrival_us >= from && packet.arrival_us < until) {
                ++packets;
                ++fates[static_cast<size_t>(packet.fate)];
            }
        }
        std::fprintf(
            users_, "%s,%llu,%d,%.3f,%.2f,%d,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%.6f\n", scenario, seed,
            number, user.mean_snr_db, user.distance_m, user.line_of_sight ? 1 : 0, static_cast<long long>(packets),
            static_cast<long long>(fates[0]), static_cast<long long>(fates[1]), static_cast<long long>(fates[2]),
            static_cast<long long>(fates[3]), static_cast<long long>(fates[4]),
            static_cast<long long>(user.first_transmissions), static_cast<long long>(user.failed_first_transmissions),
            static_cast<long long>(user.missed_grants), static_cast<long long>(user.resource_blocks_used),
            cell.resource_use);

        const auto arrivals = reassemble_nr(user, std::llround(run.reassembly_ms * 1000.0));
        if (holes_ != nullptr) {
            const std::vector<int64_t> decoded = frame_decoding_times(user);
            for (const Hole& hole : find_holes(user, arrivals, false)) {
                if (hole.detected_us < from || hole.detected_us >= until) {
                    continue;
                }
                const auto own_frame = static_cast<size_t>(hole.frame);
                const bool on_time =
                    decoded[own_frame] != kNever && decoded[own_frame] <= user.frames[own_frame].arrival_us + budget_us;
                std::fprintf(holes_, "%s,%llu,%d,%lld,%d,%d,%d,%d,%d,%.3f,%.3f,%d,%.3f,%d,%s,%d,", scenario, seed,
                             number, static_cast<long long>(hole.detected_us), hole.first_count, hole.frame,
                             hole.missing_packets, hole.pending_processes, hole.most_grants, hole.oldest_pending_ms,
                             hole.silence_before_ms, hole.recent_holes, hole.quality_offset_db, hole.last_mcs,
                             fate_name(hole.fate), on_time ? 1 : 0);
                // Time from the detection to the deadline of the first frame that the hole can still delay.
                for (size_t f = own_frame; f < user.frames.size(); ++f) {
                    const int64_t deadline = user.frames[f].arrival_us + budget_us;
                    if (decoded[f] >= hole.detected_us && decoded[f] <= deadline) {
                        std::fprintf(holes_, "%.3f", static_cast<double>(deadline - hole.detected_us) / 1000.0);
                        break;
                    }
                }
                std::fprintf(holes_, ",");
                if (hole.filled_us != kNever) {
                    std::fprintf(holes_, "%.3f", static_cast<double>(hole.filled_us - hole.detected_us) / 1000.0);
                }
                std::fprintf(holes_, "\n");
            }
        }

        for (const ReceiverSettings& settings : run.receivers) {
            const ReceiverOutcome outcome = run_receiver(settings, user, arrivals, tree, from, until);
            const double timer_ms = static_cast<double>(settings.timer_us) / 1000.0;
            std::vector<double> delays;
            const FrameCounts counts = count_frames(user, outcome, budget_us, from, until, &delays);
            std::sort(delays.begin(), delays.end());
            int64_t delivered = 0;
            int64_t given_up = 0;
            for (size_t i = 0; i < user.packets.size(); ++i) {
                const Packet& packet = user.packets[i];
                if (packet.arrival_us >= from && packet.arrival_us < until) {
                    delivered += outcome.delivered_us[i] != kNever ? 1 : 0;
                    given_up += packet.fate == Fate::kArrived && outcome.delivered_us[i] == kNever ? 1 : 0;
                }
            }
            std::fprintf(receivers_,
                         "%s,%llu,%d,%s,%g,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,"
                         "%.3f,%.3f,%.3f,%.3f",
                         scenario, seed, number, settings.name.c_str(), timer_ms, static_cast<long long>(counts.frames),
                         static_cast<long long>(counts.on_time), static_cast<long long>(counts.lost_on_radio),
                         static_cast<long long>(counts.discarded), static_cast<long long>(counts.late_on_radio),
                         static_cast<long long>(counts.given_up), static_cast<long long>(counts.held),
                         static_cast<long long>(delivered), static_cast<long long>(given_up),
                         static_cast<long long>(outcome.out_of_order), static_cast<long long>(outcome.holds),
                         static_cast<long long>(outcome.expiries), static_cast<long long>(outcome.early_releases),
                         static_cast<double>(outcome.held_us[kWaitRecovery]) / 1000.0,
                         static_cast<double>(outcome.held_us[kWaitRadioLoss]) / 1000.0,
                         static_cast<double>(outcome.held_us[kWaitDiscard]) / 1000.0, measured_ms);
            for (const double share : {0.5, 0.95, 0.99}) {
                print_quantile(receivers_, delays, share);
            }
            std::fprintf(receivers_, "\n");

            if (deliveries_ != nullptr) {
                for (size_t i = 0; i < user.packets.size(); ++i) {
                    const Packet& packet = user.packets[i];
                    std::fprintf(deliveries_, "%s,%llu,%d,%s,%g,%zu,%d,%d,%lld,%lld,%lld,%s\n", scenario, seed, number,
                                 settings.name.c_str(), timer_ms, i, packet.frame, packet.bytes,
                                 static_cast<long long>(packet.arrival_us), static_cast<long long>(packet.complete_us),
                                 static_cast<long long>(outcome.delivered_us[i]), fate_name(packet.fate));
                }
            }
            if (silences_ != nullptr) {
                std::vector<int64_t> times;
                for (const int64_t time : outcome.delivered_us) {
                    if (time >= from && time < until) {
                        times.push_back(time);
                    }
                }
                std::sort(times.begin(), times.end());
                std::map<int64_t, int64_t> lengths;
                for (size_t i = 1; i < times.size(); ++i) {
                    ++lengths[times[i] - times[i - 1]];
                }
                for (const auto& [length, count] : lengths) {
                    std::fprintf(silences_, "%s,%llu,%d,%s,%g,%lld,%lld\n", scenario, seed, number,
                                 settings.name.c_str(), timer_ms, static_cast<long long>(length),
                                 static_cast<long long>(count));
                }
            }
        }
    }
}

}  // namespace synnetqos
