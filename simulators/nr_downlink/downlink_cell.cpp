#include "downlink_cell.hpp"

#include <algorithm>
#include <cmath>
#include <deque>
#include <memory>
#include <stdexcept>
#include <tuple>

namespace synnetqos {

namespace {

int64_t to_us(double milliseconds) { return std::llround(milliseconds * 1000.0); }

struct HarqProcess {
    bool busy = false;
    bool waiting_for_feedback = false;
    int block = -1;
    double collected_snr = 0.0;
    bool grant_received = false;  // the user holds at least one grant for the current block
};

struct Feedback {
    int user;
    int process;
    bool ack;
    Fate loss;  // cause to record if this ACK releases a block that was never decoded
    bool first_transmission;
};

struct QueuedPacket {
    int32_t count;
    int32_t sent_bytes;
};

struct User {
    UserLink link;
    std::unique_ptr<FadingProcess> fading;
    std::vector<HarqProcess> harq;
    std::deque<QueuedPacket> queue;
    std::vector<bool> neighbour_on;       // per neighbour and part of the band
    std::vector<double> interference_mw;  // per part of the band
    std::vector<int32_t> pending_notice;
    RandomStream interference;
    RandomStream decoding;
    size_t next_packet = 0;
    double snr_now = 0.0;
    double reported_snr_db = 0.0;
    std::deque<std::pair<int64_t, double>> quality_in_flight;  // slot of use and measured SNR
    double margin_db = 0.0;
    double average_rate = 1.0;
    int32_t next_segment_number = 0;
    int64_t last_served_slot = -1;
};

void create_traffic(UserRecord& record, const CellSettings& s, RandomStream& random, double duration_s) {
    const TrafficSettings& t = s.traffic;
    if (t.kind == "constant") {
        const int64_t interval = to_us(t.packet_interval_ms);
        const int64_t start = static_cast<int64_t>(random.uniform() * static_cast<double>(interval));
        for (int64_t time = start; time < static_cast<int64_t>(duration_s * 1e6); time += interval) {
            Frame frame{time, static_cast<int32_t>(record.packets.size()), 1};
            Packet packet;
            packet.arrival_us = time;
            packet.bytes = t.packet_bytes;
            packet.frame = static_cast<int32_t>(record.frames.size());
            record.frames.push_back(frame);
            record.packets.push_back(packet);
        }
        return;
    }
    if (t.kind != "video") {
        throw std::invalid_argument("Unknown traffic kind: " + t.kind);
    }
    const double period_ms = 1000.0 / t.frames_per_second;
    const double mean_bytes = t.rate_mbps * 1e6 / t.frames_per_second / 8.0;
    const double offset_ms = random.uniform() * period_ms;
    int64_t previous = -1;
    for (int64_t index = 0; static_cast<double>(index) * period_ms < duration_s * 1000.0; ++index) {
        const double jitter =
            t.jitter_deviation_ms > 0.0
                ? random.truncated_normal(0.0, t.jitter_deviation_ms, -t.jitter_limit_ms, t.jitter_limit_ms)
                : 0.0;
        const double size = random.truncated_normal(mean_bytes, t.size_deviation * mean_bytes, t.size_low * mean_bytes,
                                                    t.size_high * mean_bytes);
        const int64_t arrival = std::max(
            previous + 1, to_us(offset_ms + t.jitter_limit_ms + static_cast<double>(index) * period_ms + jitter));
        previous = arrival;
        Frame frame{arrival, static_cast<int32_t>(record.packets.size()), 0};
        for (int32_t left = static_cast<int32_t>(std::lround(size)); left > 0; left -= t.packet_bytes) {
            Packet packet;
            packet.arrival_us = arrival;
            packet.bytes = std::min(left, t.packet_bytes);
            packet.frame = static_cast<int32_t>(record.frames.size());
            record.packets.push_back(packet);
            ++frame.packets;
        }
        record.frames.push_back(frame);
    }
}

// Drop packets that outlived the discard timer and have not been touched by the transmitter.
// Packets queue in order of arrival, so expired ones sit at the head behind a partly sent packet.
void discard_expired(User& user, UserRecord& record, const CellSettings& s, int64_t now) {
    if (s.discard_ms <= 0.0) {
        return;
    }
    const int64_t limit = to_us(s.discard_ms);
    while (!user.queue.empty()) {
        const size_t position = user.queue.front().sent_bytes > 0 ? 1 : 0;
        if (position >= user.queue.size()) {
            return;
        }
        const int32_t count = user.queue[position].count;
        Packet& packet = record.packets[count];
        if (now - packet.arrival_us < limit) {
            return;
        }
        packet.fate = Fate::kDiscarded;
        packet.discarded_us = now;
        user.pending_notice.push_back(count);
        user.queue.erase(user.queue.begin() + static_cast<std::ptrdiff_t>(position));
    }
}

int64_t queued_bytes(const User& user, const UserRecord& record, int header_bytes) {
    int64_t total = 0;
    for (const QueuedPacket& entry : user.queue) {
        total += record.packets[entry.count].bytes - entry.sent_bytes + header_bytes;
    }
    return total;
}

// Fill a transport block from the head of the queue, segmenting the last packet if needed.
TransportBlock build_block(User& user, UserRecord& record, int capacity, int header_bytes) {
    TransportBlock block;
    block.bytes = capacity;
    int room = capacity;
    while (!user.queue.empty() && room > header_bytes) {
        QueuedPacket& head = user.queue.front();
        Packet& packet = record.packets[head.count];
        const int left = packet.bytes - head.sent_bytes;
        const int taken = std::min(left, room - header_bytes);
        block.segments.push_back({head.count, head.sent_bytes, taken});
        room -= taken + header_bytes;
        if ((taken < packet.bytes) && packet.segment_number < 0) {
            packet.segment_number = user.next_segment_number++;
        }
        head.sent_bytes += taken;
        if (head.sent_bytes == packet.bytes) {
            user.queue.pop_front();
        }
    }
    block.discard_notice.swap(user.pending_notice);
    return block;
}

// One sector with its users. Every slot updates the channel, reads the feedback, repeats failed
// blocks and then sends new data.
class Cell {
  public:
    Cell(const CellSettings& settings, uint64_t seed);
    CellRecord run();

  private:
    void add_user(int number, uint64_t seed, double duration_s);
    void receive_arrivals(int number, int64_t now);
    void update_channel(int number, int64_t slot);
    void read_feedback(int64_t slot);
    void send_slot(int64_t slot);
    void repeat_blocks(int64_t slot, int elements);
    void send_new_blocks(int64_t slot, int elements);
    double scheduling_metric(const User& user, const UserRecord& record, int64_t slot, double rate) const;
    void transmit(int64_t slot, int number, int process_index, int resource_blocks);
    int64_t feedback_slot(int64_t slot) const;
    void settle_packets(UserRecord& record) const;

    const CellSettings& s_;
    int64_t slot_us_;
    int64_t slots_;
    bool fixed_;  // fixed error rates replace the radio model
    CellRecord cell_;
    std::vector<User> users_;
    std::vector<std::vector<Feedback>> feedback_;  // by the slot in which the gNB can use it
    int64_t blocks_offered_ = 0;
    int64_t blocks_used_ = 0;
    // Resources of the current slot.
    int available_ = 0;
    int served_ = 0;
    std::vector<bool> in_slot_;
};

Cell::Cell(const CellSettings& settings, uint64_t seed)
    : s_(settings), slot_us_(to_us(settings.slot_ms)), slots_(0), fixed_(!settings.fixed_error.empty()) {
    const double duration_s = s_.warmup_s + s_.measured_s + s_.drain_s;
    slots_ = static_cast<int64_t>(std::llround(duration_s * 1e6)) / slot_us_;
    feedback_.resize(slots_ + 64);
    cell_.measured_from_us = to_us(s_.warmup_s * 1000.0);
    cell_.measured_until_us = to_us((s_.warmup_s + s_.measured_s) * 1000.0);
    cell_.end_us = slots_ * slot_us_;
    cell_.users.resize(s_.users);
    users_.reserve(s_.users);
    for (int number = 0; number < s_.users; ++number) {
        add_user(number, seed, duration_s);
    }
}

void Cell::add_user(int number, uint64_t seed, double duration_s) {
    // Each user owns separate streams for position, traffic, fading, interference and decoding.
    const uint64_t base = static_cast<uint64_t>(number) * 16;
    RandomStream placement(seed, base + 1);
    RandomStream traffic(seed, base + 2);
    RandomStream fading(seed, base + 3);
    User user{.link = {},
              .fading = nullptr,
              .harq = std::vector<HarqProcess>(s_.harq_processes),
              .queue = {},
              .neighbour_on = {},
              .interference_mw = {},
              .pending_notice = {},
              .interference = RandomStream(seed, base + 4),
              .decoding = RandomStream(seed, base + 5),
              .quality_in_flight = {}};
    UserRecord& record = cell_.users[number];
    create_traffic(record, s_, traffic, duration_s);
    if (!fixed_) {
        user.link = place_user(placement, s_.radio);
        user.fading = std::make_unique<FadingProcess>(fading, s_.radio, s_.slot_ms / 1000.0);
        const auto parts = static_cast<size_t>(s_.radio.neighbour_band_parts);
        user.neighbour_on.assign(user.link.strong_neighbours_mw.size() * parts, false);
        user.interference_mw.assign(parts, 0.0);
        for (size_t i = 0; i < user.neighbour_on.size(); ++i) {
            user.neighbour_on[i] = user.interference.chance(s_.radio.neighbour_activity);
        }
        double interference = user.link.other_neighbours_mw + user.link.noise_mw;
        for (const double power : user.link.strong_neighbours_mw) {
            interference += power * s_.radio.neighbour_activity;
        }
        record.mean_snr_db = to_db(user.link.signal_mw * s_.radio.branches / interference);
        record.distance_m = user.link.distance_m;
        record.line_of_sight = user.link.line_of_sight;
        user.reported_snr_db = record.mean_snr_db;
    }
    users_.push_back(std::move(user));
}

CellRecord Cell::run() {
    for (int64_t slot = 0; slot < slots_; ++slot) {
        for (int number = 0; number < s_.users; ++number) {
            receive_arrivals(number, slot * slot_us_);
            if (!fixed_) {
                update_channel(number, slot);
            }
        }
        read_feedback(slot);
        send_slot(slot);
    }
    for (UserRecord& record : cell_.users) {
        settle_packets(record);
    }
    cell_.resource_use =
        blocks_offered_ > 0 ? static_cast<double>(blocks_used_) / static_cast<double>(blocks_offered_) : 0.0;
    return std::move(cell_);
}

void Cell::receive_arrivals(int number, int64_t now) {
    User& user = users_[number];
    const std::vector<Packet>& packets = cell_.users[number].packets;
    while (user.next_packet < packets.size() && packets[user.next_packet].arrival_us <= now) {
        user.queue.push_back({static_cast<int32_t>(user.next_packet), 0});
        ++user.next_packet;
    }
}

void Cell::update_channel(int number, int64_t slot) {
    User& user = users_[number];
    // Two-state neighbour activity with the configured mean on-time.
    const double leave_on = 1.0 / s_.radio.neighbour_on_slots;
    const double activity = s_.radio.neighbour_activity;
    const double leave_off = activity < 1.0 ? leave_on * activity / (1.0 - activity) : 1.0;
    const size_t parts = user.interference_mw.size();
    std::fill(user.interference_mw.begin(), user.interference_mw.end(),
              user.link.other_neighbours_mw + user.link.noise_mw);
    for (size_t i = 0; i < user.neighbour_on.size(); ++i) {
        if (user.interference.chance(user.neighbour_on[i] ? leave_on : leave_off)) {
            user.neighbour_on[i] = !user.neighbour_on[i];
        }
        if (user.neighbour_on[i]) {
            user.interference_mw[i % parts] += user.link.strong_neighbours_mw[i / parts];
        }
    }
    user.fading->advance();
    user.snr_now = effective_snr(user.fading->subband_gain(), user.link.signal_mw, user.interference_mw);
    if ((slot + number) % s_.quality_period_slots == 0) {
        const double measured = to_db(std::max(user.snr_now, 1e-6));
        user.quality_in_flight.emplace_back(slot + s_.quality_delay_slots, measured);
        cell_.users[number].channel_quality_db.emplace_back(slot * slot_us_, static_cast<float>(measured));
    }
    while (!user.quality_in_flight.empty() && user.quality_in_flight.front().first <= slot) {
        user.reported_snr_db = user.quality_in_flight.front().second;
        user.quality_in_flight.pop_front();
    }
}

void Cell::read_feedback(int64_t slot) {
    for (const Feedback& answer : feedback_[slot]) {
        User& user = users_[answer.user];
        HarqProcess& process = user.harq[answer.process];
        TransportBlock& block = cell_.users[answer.user].blocks[process.block];
        process.waiting_for_feedback = false;
        if (answer.first_transmission) {
            const double step = s_.link_margin_step_db;
            user.margin_db += answer.ack ? -step * s_.target_error_rate / (1.0 - s_.target_error_rate) : step;
            user.margin_db = std::clamp(user.margin_db, -10.0, 10.0);
        }
        if (answer.ack || block.transmissions >= s_.max_transmissions) {
            if (block.decoded_us == kNever) {
                block.fate = answer.ack ? answer.loss : Fate::kHarqExhausted;
            }
            block.released_us = slot * slot_us_;
            process = HarqProcess{};
        }
    }
}

void Cell::send_slot(int64_t slot) {
    const char kind = s_.slot_pattern[slot % static_cast<int64_t>(s_.slot_pattern.size())];
    if (kind == 'U') {
        return;
    }
    const int elements = kind == 'S' ? s_.special_slot_elements : s_.full_slot_elements;
    available_ = s_.resource_blocks;
    blocks_offered_ += s_.resource_blocks;
    served_ = 0;
    in_slot_.assign(s_.users, false);
    repeat_blocks(slot, elements);
    send_new_blocks(slot, elements);
}

// Failed blocks go first, the oldest one at the front.
void Cell::repeat_blocks(int64_t slot, int elements) {
    std::vector<std::tuple<int64_t, int, int>> repeats;
    for (int u = 0; u < s_.users; ++u) {
        for (int p = 0; p < s_.harq_processes; ++p) {
            const HarqProcess& process = users_[u].harq[p];
            if (process.busy && !process.waiting_for_feedback) {
                repeats.emplace_back(cell_.users[u].blocks[process.block].first_sent_us, u, p);
            }
        }
    }
    std::sort(repeats.begin(), repeats.end());
    for (const auto& [sent, u, p] : repeats) {
        if (in_slot_[u] || served_ >= s_.users_per_slot) {
            continue;
        }
        const TransportBlock& block = cell_.users[u].blocks[users_[u].harq[p].block];
        const double bits_per_block = elements * kSpectralEfficiency[block.mcs] * s_.radio.layers;
        const int needed = static_cast<int>(std::ceil(block.bytes * 8.0 / bits_per_block));
        if (needed <= available_) {
            available_ -= needed;
            in_slot_[u] = true;
            ++served_;
            transmit(slot, u, p, needed);
        }
    }
}

double Cell::scheduling_metric(const User& user, const UserRecord& record, int64_t slot, double rate) const {
    if (s_.scheduler == "delay") {
        const int64_t waiting_us = slot * slot_us_ - record.packets[user.queue.front().count].arrival_us;
        return (static_cast<double>(waiting_us) / 1000.0 + s_.slot_ms) * rate / user.average_rate;
    }
    if (s_.scheduler == "proportional") {
        return rate / user.average_rate;
    }
    if (s_.scheduler == "round_robin") {
        return static_cast<double>(slot - user.last_served_slot);
    }
    throw std::invalid_argument("Unknown scheduler: " + s_.scheduler);
}

void Cell::send_new_blocks(int64_t slot, int elements) {
    std::vector<std::pair<double, int>> order;
    std::vector<int> mcs(s_.users, 0);
    for (int u = 0; u < s_.users; ++u) {
        User& user = users_[u];
        UserRecord& record = cell_.users[u];
        discard_expired(user, record, s_, slot * slot_us_);
        if (user.queue.empty() || in_slot_[u]) {
            continue;
        }
        mcs[u] = fixed_ ? 15 : choose_mcs(user.reported_snr_db - user.margin_db, 0.5, s_.radio);
        order.emplace_back(-scheduling_metric(user, record, slot, kSpectralEfficiency[mcs[u]]), u);
    }
    std::sort(order.begin(), order.end());

    std::vector<double> served_bits(s_.users, 0.0);
    for (const auto& [negative_metric, u] : order) {
        if (available_ <= 0 || served_ >= s_.users_per_slot) {
            break;
        }
        User& user = users_[u];
        UserRecord& record = cell_.users[u];
        const auto idle =
            std::find_if(user.harq.begin(), user.harq.end(), [](const HarqProcess& process) { return !process.busy; });
        if (idle == user.harq.end()) {
            continue;
        }
        const double bits_per_block = elements * kSpectralEfficiency[mcs[u]] * s_.radio.layers;
        const auto waiting = static_cast<double>(queued_bytes(user, record, s_.header_bytes));
        const double wanted = std::ceil(waiting * 8.0 / bits_per_block);
        const int granted = static_cast<int>(std::min(static_cast<double>(available_), wanted));
        const int capacity = static_cast<int>(granted * bits_per_block / 8.0);
        if (capacity <= s_.header_bytes) {
            continue;
        }
        const int process = static_cast<int>(idle - user.harq.begin());
        TransportBlock block = build_block(user, record, capacity, s_.header_bytes);
        block.mcs = mcs[u];
        block.process = process;
        block.first_sent_us = slot * slot_us_;
        record.blocks.push_back(std::move(block));
        *idle = HarqProcess{};
        idle->busy = true;
        idle->block = static_cast<int>(record.blocks.size()) - 1;
        available_ -= granted;
        ++served_;
        user.last_served_slot = slot;
        served_bits[u] = capacity * 8.0;
        transmit(slot, u, process, granted);
    }
    for (int u = 0; u < s_.users; ++u) {
        const double rate = served_bits[u] / (elements * s_.resource_blocks);
        users_[u].average_rate = std::max(0.98 * users_[u].average_rate + 0.02 * rate, 0.01);
    }
}

// Send one block and work out what the user decodes and what the gNB reads back.
void Cell::transmit(int64_t slot, int number, int process_index, int resource_blocks) {
    User& user = users_[number];
    UserRecord& record = cell_.users[number];
    HarqProcess& process = user.harq[process_index];
    TransportBlock& block = record.blocks[process.block];
    const int64_t now = slot * slot_us_;
    const int64_t decision = now + slot_us_ + s_.decode_delay_us;
    const int attempt = block.transmissions++;
    record.resource_blocks_used += resource_blocks;
    blocks_used_ += resource_blocks;

    const bool grant_missed = user.decoding.chance(s_.missed_grant);
    const double decoding_draw = user.decoding.uniform();
    const double feedback_draw = user.decoding.uniform();
    if (grant_missed) {
        ++record.missed_grants;
    } else {
        // The user sees a toggled new-data indicator on the first grant it receives for a block.
        record.events.push_back({now, UserEventKind::kGrant, process_index, process.block, !process.grant_received});
        process.grant_received = true;
        double error = 0.0;
        if (fixed_) {
            error = s_.fixed_error[std::min<size_t>(attempt, s_.fixed_error.size() - 1)];
        } else {
            process.collected_snr += user.snr_now;
            error = block_error_rate(to_db(process.collected_snr), block.mcs, s_.radio);
        }
        if (block.decoded_us == kNever) {
            const bool decoded = decoding_draw >= error;
            if (decoded) {
                block.decoded_us = decision;
                block.fate = Fate::kArrived;
            }
            const auto kind = decoded ? UserEventKind::kDecoded : UserEventKind::kDecodeFailed;
            record.events.push_back({decision, kind, process_index, process.block, false});
        }
    }
    const bool holds_block = block.decoded_us != kNever;
    if (attempt == 0) {
        ++record.first_transmissions;
        record.failed_first_transmissions += holds_block ? 0 : 1;
    }

    Feedback answer{number, process_index, false, Fate::kHarqExhausted, attempt == 0};
    if (grant_missed) {
        answer.ack = feedback_draw < s_.missed_grant_as_ack;
        answer.loss = Fate::kMissedGrantAsAck;
    } else if (holds_block) {
        answer.ack = feedback_draw >= s_.ack_as_nack;
    } else {
        answer.ack = feedback_draw < s_.nack_as_ack;
        answer.loss = Fate::kNackReadAsAck;
    }
    process.waiting_for_feedback = true;
    const int64_t usable = feedback_slot(slot) + s_.scheduling_delay_slots;
    if (usable < static_cast<int64_t>(feedback_.size())) {
        feedback_[usable].push_back(answer);
    }
}

// First slot with uplink symbols after the feedback delay.
int64_t Cell::feedback_slot(int64_t slot) const {
    int64_t report = slot + s_.feedback_delay_slots;
    while (true) {
        const char kind = s_.slot_pattern[report % static_cast<int64_t>(s_.slot_pattern.size())];
        if (kind == 'U' || kind == 'F') {
            return report;
        }
        ++report;
    }
}

// Find out which packets are complete and when their last byte was decoded.
void Cell::settle_packets(UserRecord& record) const {
    std::vector<int32_t> missing;
    missing.reserve(record.packets.size());
    for (const Packet& packet : record.packets) {
        missing.push_back(packet.bytes);
    }
    for (const TransportBlock& block : record.blocks) {
        for (const Segment& segment : block.segments) {
            Packet& packet = record.packets[segment.count];
            if (block.fate == Fate::kArrived) {
                missing[segment.count] -= segment.bytes;
                packet.complete_us = std::max(packet.complete_us, block.decoded_us);
            } else if (packet.fate == Fate::kUnfinished) {
                packet.fate = block.fate;
            }
        }
    }
    for (size_t i = 0; i < record.packets.size(); ++i) {
        Packet& packet = record.packets[i];
        if (missing[i] == 0) {
            packet.fate = Fate::kArrived;
        } else {
            packet.complete_us = kNever;
        }
    }
    std::stable_sort(record.events.begin(), record.events.end(),
                     [](const UserEvent& a, const UserEvent& b) { return a.time_us < b.time_us; });
}

}  // namespace

CellRecord simulate_cell(const CellSettings& settings, uint64_t seed) { return Cell(settings, seed).run(); }

}  // namespace synnetqos
