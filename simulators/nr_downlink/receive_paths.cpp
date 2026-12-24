#include "receive_paths.hpp"

#include <algorithm>
#include <map>
#include <set>

namespace synnetqos {

namespace {

constexpr int64_t kFar = INT64_MAX;

bool lost_on_radio(Fate fate) {
    return fate == Fate::kHarqExhausted || fate == Fate::kNackReadAsAck || fate == Fate::kMissedGrantAsAck;
}

HoldCause cause_of(Fate fate) {
    if (lost_on_radio(fate)) {
        return kWaitRadioLoss;
    }
    return fate == Fate::kDiscarded ? kWaitDiscard : kWaitRecovery;
}

// Accumulates waiting time inside the measured interval.
class HoldClock {
  public:
    HoldClock(ReceiverOutcome& outcome, int64_t from, int64_t until) : outcome_(outcome), from_(from), until_(until) {}

    void update(int64_t now, bool blocked, int64_t unit, HoldCause cause) {
        if (blocked_ && (!blocked || unit != unit_)) {
            const int64_t start = std::max(since_, from_);
            const int64_t end = std::min(now, until_);
            if (end > start) {
                outcome_.held_us[cause_] += end - start;
            }
            blocked_ = false;
        }
        if (blocked && !blocked_) {
            blocked_ = true;
            since_ = now;
            unit_ = unit;
            cause_ = cause;
        }
    }

    bool measured(int64_t now) const { return now >= from_ && now < until_; }

  private:
    ReceiverOutcome& outcome_;
    int64_t from_;
    int64_t until_;
    bool blocked_ = false;
    int64_t since_ = 0;
    int64_t unit_ = 0;
    HoldCause cause_ = kWaitRecovery;
};

// HARQ processes as the user can follow them from received grants and its own decoding.
class ProcessView {
  public:
    void apply(const UserEvent& event) {
        State& state = states_[event.process];
        if (event.kind == UserEventKind::kGrant) {
            if (event.new_data) {
                ++state.generation;
                state.decoded = false;
                state.grants = 0;
                state.first_grant_us = event.time_us;
            }
            ++state.grants;
        } else if (event.kind == UserEventKind::kDecoded) {
            state.decoded = true;
        }
    }

    std::vector<std::pair<int, int64_t>> pending() const {
        std::vector<std::pair<int, int64_t>> result;
        for (const auto& [process, state] : states_) {
            if (state.generation > 0 && !state.decoded) {
                result.emplace_back(process, state.generation);
            }
        }
        return result;
    }

    // A block is settled once decoded or once its process carries new data.
    bool settled(const std::pair<int, int64_t>& block) const {
        const State& state = states_.at(block.first);
        return state.generation != block.second || state.decoded;
    }

    std::pair<int, int64_t> current(int process) const { return {process, states_.at(process).generation}; }
    int grants(int process) const { return states_.at(process).grants; }
    int64_t first_grant_us(int process) const { return states_.at(process).first_grant_us; }

  private:
    struct State {
        int64_t generation = 0;
        bool decoded = false;
        int grants = 0;
        int64_t first_grant_us = 0;
    };
    std::map<int, State> states_;
};

struct NoticeArrival {
    int64_t time_us;
    int32_t block;
};

std::vector<int> decoding_order(const UserRecord& user) {
    std::vector<int> order;
    for (size_t i = 0; i < user.blocks.size(); ++i) {
        if (user.blocks[i].decoded_us != kNever) {
            order.push_back(static_cast<int>(i));
        }
    }
    std::stable_sort(order.begin(), order.end(),
                     [&](int a, int b) { return user.blocks[a].decoded_us < user.blocks[b].decoded_us; });
    return order;
}

// TS 36.322 clause 5.1.2.2. One RLC unit per transport block, numbered at first transmission.
ReceiverOutcome run_rlc_reordering(const ReceiverSettings& settings, const UserRecord& user, int64_t from,
                                   int64_t until) {
    constexpr int64_t kWindow = 512;
    ReceiverOutcome outcome;
    outcome.delivered_us.assign(user.packets.size(), kNever);
    HoldClock clock(outcome, from, until);
    std::vector<bool> stored(user.blocks.size() + 1, false);
    int64_t lowest = 0;   // VR(UR)
    int64_t trigger = 0;  // VR(UX)
    int64_t highest = 0;  // VR(UH)
    int64_t timer = kFar;

    // Reassembly state across consecutive units.
    int64_t expected_unit = 0;
    int32_t partial_count = -1;
    int32_t partial_bytes = 0;

    auto unpack = [&](int64_t unit, int64_t now) {
        if (unit != expected_unit) {
            partial_count = -1;
        }
        expected_unit = unit + 1;
        for (const Segment& segment : user.blocks[unit].segments) {
            const bool starts = segment.offset == 0;
            const bool continues = segment.count == partial_count && segment.offset == partial_bytes;
            if (!starts && !continues) {
                partial_count = -1;
                continue;
            }
            partial_count = segment.count;
            partial_bytes = segment.offset + segment.bytes;
            if (partial_bytes == user.packets[segment.count].bytes) {
                outcome.delivered_us[segment.count] = now;
                partial_count = -1;
            }
        }
    };
    auto unpack_range = [&](int64_t begin, int64_t end, int64_t now) {
        for (int64_t unit = std::max<int64_t>(begin, 0); unit < end; ++unit) {
            if (stored[unit]) {
                unpack(unit, now);
                stored[unit] = false;
            }
        }
    };
    auto start_timer = [&](int64_t now) {
        timer = now + settings.timer_us;
        trigger = highest;
        outcome.holds += clock.measured(now) ? 1 : 0;
    };
    auto track = [&](int64_t now) {
        const bool blocked = lowest < highest;
        clock.update(now, blocked, lowest, blocked ? cause_of(user.blocks[lowest].fate) : kWaitRecovery);
    };
    std::vector<bool> seen(user.blocks.size() + 1, false);
    auto expire = [&]() {
        const int64_t now = timer;
        outcome.expiries += clock.measured(now) ? 1 : 0;
        int64_t next = trigger;
        while (next < static_cast<int64_t>(seen.size()) && seen[next]) {
            ++next;
        }
        unpack_range(lowest, next, now);
        lowest = next;
        timer = kFar;
        if (highest > lowest) {
            start_timer(now);
        }
        track(now);
    };

    for (const int index : decoding_order(user)) {
        const int64_t now = user.blocks[index].decoded_us;
        while (timer < now) {
            expire();
        }
        const int64_t unit = index;
        if (unit < lowest) {
            continue;
        }
        stored[unit] = true;
        seen[unit] = true;
        if (unit >= highest) {
            highest = unit + 1;
            const int64_t floor = highest - kWindow;
            if (floor > lowest) {
                unpack_range(lowest, floor, now);
                lowest = floor;
            }
        }
        if (seen[lowest]) {
            int64_t next = lowest;
            while (next < static_cast<int64_t>(seen.size()) && seen[next]) {
                ++next;
            }
            unpack_range(lowest, next, now);
            lowest = next;
        }
        if (timer != kFar && trigger <= lowest) {
            timer = kFar;
        }
        if (timer == kFar && highest > lowest) {
            start_timer(now);
        }
        track(now);
    }
    while (timer != kFar) {
        expire();
    }
    return outcome;
}

}  // namespace

double ReleaseTree::predict(const std::array<double, 8>& values) const {
    int node = 0;
    while (feature[node] >= 0) {
        node = values[feature[node]] <= threshold[node] ? left[node] : right[node];
    }
    return lost_share[node];
}

std::array<double, 8> hole_features(const Hole& hole) {
    return {static_cast<double>(hole.missing_packets),
            static_cast<double>(hole.pending_processes),
            static_cast<double>(hole.most_grants),
            hole.oldest_pending_ms,
            hole.silence_before_ms,
            static_cast<double>(hole.recent_holes),
            hole.quality_offset_db,
            static_cast<double>(hole.last_mcs)};
}

std::vector<PacketArrival> reassemble_nr(const UserRecord& user, int64_t reassembly_us) {
    constexpr int64_t kWindow = 2048;  // twelve-bit sequence number
    std::vector<PacketArrival> arrivals;
    struct Partial {
        int32_t count = -1;
        int32_t bytes = 0;
        int32_t last_byte = 0;
        bool delivered = false;
        bool dropped = false;
    };
    std::map<int64_t, Partial> buffer;
    int64_t next_reassembly = 0;  // RX_Next_Reassembly
    int64_t trigger = 0;          // RX_Timer_Trigger
    int64_t next_highest = 0;     // RX_Next_Highest
    int64_t timer = kFar;

    auto first_open = [&](int64_t number) {
        while (true) {
            const auto entry = buffer.find(number);
            if (entry == buffer.end() || !entry->second.delivered) {
                return number;
            }
            ++number;
        }
    };
    auto gap_inside = [&](int64_t number) {
        const auto entry = buffer.find(number);
        return entry != buffer.end() && entry->second.bytes < entry->second.last_byte;
    };
    auto waiting = [&]() {
        return next_highest > next_reassembly + 1 ||
               (next_highest == next_reassembly + 1 && gap_inside(next_reassembly));
    };
    auto expire = [&]() {
        const int64_t now = timer;
        next_reassembly = first_open(trigger);
        for (auto entry = buffer.begin(); entry != buffer.end() && entry->first < next_reassembly;) {
            entry = buffer.erase(entry);
        }
        timer = kFar;
        if (waiting()) {
            timer = now + reassembly_us;
            trigger = next_highest;
        }
    };

    for (const int index : decoding_order(user)) {
        const int64_t now = user.blocks[index].decoded_us;
        while (timer < now) {
            expire();
        }
        for (const Segment& segment : user.blocks[index].segments) {
            const Packet& packet = user.packets[segment.count];
            if (packet.segment_number < 0) {
                arrivals.push_back({now, segment.count});
                continue;
            }
            const int64_t number = packet.segment_number;
            if (number < next_reassembly) {
                continue;
            }
            Partial& partial = buffer[number];
            partial.count = segment.count;
            partial.bytes += segment.bytes;
            partial.last_byte = std::max(partial.last_byte, segment.offset + segment.bytes);
            if (partial.bytes == packet.bytes) {
                partial.delivered = true;
                arrivals.push_back({now, segment.count});
                if (number == next_reassembly) {
                    next_reassembly = first_open(next_reassembly);
                }
            }
            if (number >= next_highest) {
                next_highest = number + 1;
                if (next_reassembly < next_highest - kWindow) {
                    next_reassembly = first_open(next_highest - kWindow);
                }
            }
            if (timer != kFar &&
                (trigger <= next_reassembly || (next_highest == next_reassembly + 1 && !gap_inside(next_reassembly)))) {
                timer = kFar;
            }
            if (timer == kFar && waiting()) {
                timer = now + reassembly_us;
                trigger = next_highest;
            }
        }
        while (!buffer.empty() && buffer.begin()->first < next_reassembly) {
            buffer.erase(buffer.begin());
        }
    }
    return arrivals;
}

std::vector<Hole> find_holes(const UserRecord& user, const std::vector<PacketArrival>& arrivals,
                             bool numbered_at_transmission) {
    std::vector<int64_t> arrived(user.packets.size(), kNever);
    for (const PacketArrival& arrival : arrivals) {
        arrived[arrival.count] = arrival.time_us;
    }
    std::vector<Hole> holes;
    ProcessView view;
    size_t event = 0;
    size_t quality = 0;
    double quality_sum = 0.0;
    int32_t next = 0;
    int64_t previous_arrival = 0;
    int32_t last_mcs = 0;
    size_t oldest_recent = 0;
    for (size_t i = 0; i < arrivals.size(); ++i) {
        const auto [now, count] = arrivals[i];
        for (; event < user.events.size() && user.events[event].time_us <= now; ++event) {
            view.apply(user.events[event]);
            if (user.events[event].kind == UserEventKind::kGrant) {
                last_mcs = user.blocks[user.events[event].block].mcs;
            }
        }
        for (; quality < user.channel_quality_db.size() && user.channel_quality_db[quality].first <= now; ++quality) {
            quality_sum += user.channel_quality_db[quality].second;
        }
        if (count < next) {
            continue;
        }
        for (int32_t missing = next; missing < count;) {
            const bool numbered = !(numbered_at_transmission && user.packets[missing].fate == Fate::kDiscarded);
            // Packets of the same transport block arrive together and are no hole.
            if (!numbered || arrived[missing] == now) {
                ++missing;
                continue;
            }
            Hole hole;
            hole.detected_us = now;
            hole.first_count = missing;
            while (missing < count && arrived[missing] != now) {
                ++missing;
                ++hole.missing_packets;
            }
            for (const auto& [process, generation] : view.pending()) {
                (void)generation;
                ++hole.pending_processes;
                hole.most_grants = std::max(hole.most_grants, view.grants(process));
                hole.oldest_pending_ms =
                    std::max(hole.oldest_pending_ms, static_cast<double>(now - view.first_grant_us(process)) / 1000.0);
            }
            hole.silence_before_ms = static_cast<double>(now - previous_arrival) / 1000.0;
            while (oldest_recent < holes.size() && holes[oldest_recent].detected_us < now - 100000) {
                ++oldest_recent;
            }
            hole.recent_holes = static_cast<int32_t>(holes.size() - oldest_recent);
            if (quality > 0) {
                hole.quality_offset_db =
                    user.channel_quality_db[quality - 1].second - quality_sum / static_cast<double>(quality);
            }
            hole.last_mcs = last_mcs;
            hole.frame = user.packets[hole.first_count].frame;
            hole.fate = user.packets[hole.first_count].fate;
            hole.filled_us = arrived[hole.first_count];
            if (hole.filled_us == kNever && hole.fate == Fate::kArrived) {
                hole.fate = Fate::kHarqExhausted;  // segments dropped by t-Reassembly
            }
            holes.push_back(hole);
        }
        next = count + 1;
        previous_arrival = now;
    }
    return holes;
}

ReceiverOutcome run_receiver(const ReceiverSettings& settings, const UserRecord& user,
                             const std::vector<PacketArrival>& arrivals, const ReleaseTree& tree, int64_t from,
                             int64_t until) {
    if (settings.kind == ReceiverKind::kRlcReordering) {
        return run_rlc_reordering(settings, user, from, until);
    }
    const auto packets = static_cast<int32_t>(user.packets.size());
    ReceiverOutcome outcome;
    outcome.delivered_us.assign(user.packets.size(), kNever);
    HoldClock clock(outcome, from, until);

    std::vector<int64_t> arrived(user.packets.size(), kNever);
    for (const PacketArrival& arrival : arrivals) {
        arrived[arrival.count] = arrival.time_us;
    }
    auto true_fate = [&](int32_t count) {
        const Fate fate = user.packets[count].fate;
        return fate == Fate::kArrived && arrived[count] == kNever ? Fate::kHarqExhausted : fate;
    };

    // 0 missing, 1 stored, 2 known to carry no data
    std::vector<uint8_t> state(user.packets.size() + 1, 0);
    for (int32_t count = 0; count < packets; ++count) {
        const Fate fate = true_fate(count);
        const bool unnumbered = settings.numbered_at_transmission && fate == Fate::kDiscarded;
        const bool foreseen = settings.kind == ReceiverKind::kFateKnown && fate != Fate::kArrived;
        if (unnumbered || foreseen) {
            state[count] = 2;
        }
    }

    std::vector<uint8_t> predicted_lost;  // one per packet whose hole is predicted to stay
    if (settings.kind == ReceiverKind::kDecisionTree) {
        predicted_lost.assign(user.packets.size(), 0);
        for (const Hole& hole : find_holes(user, arrivals, settings.numbered_at_transmission)) {
            if (tree.predict(hole_features(hole)) > settings.release_above) {
                for (int32_t i = 0; i < hole.missing_packets; ++i) {
                    predicted_lost[hole.first_count + i] = 1;
                }
            }
        }
    }

    int32_t deliver_next = 0;  // RX_DELIV
    int32_t next = 0;          // RX_NEXT
    int32_t reorder = 0;       // RX_REORD
    int64_t timer = kFar;
    int32_t newest_delivered = -1;
    ProcessView view;
    std::vector<std::pair<int, int64_t>> waiting_for;
    int64_t indicator_from = kFar;  // earliest time at which the HARQ indicator may end the wait
    bool check_due = false;         // the indicator has to be read at that time even if nothing else happens

    auto deliver = [&](int32_t count, int64_t now) {
        outcome.delivered_us[count] = now;
        if (count < newest_delivered) {
            ++outcome.out_of_order;
        }
        newest_delivered = std::max(newest_delivered, count);
    };
    auto deliver_consecutive = [&](int64_t now) {
        while (deliver_next < packets && state[deliver_next] != 0) {
            if (state[deliver_next] == 1) {
                deliver(deliver_next, now);
            }
            ++deliver_next;
        }
    };
    auto start_timer = [&](int64_t now) {
        reorder = next;
        timer = now + settings.timer_us;
        outcome.holds += clock.measured(now) ? 1 : 0;
        if (settings.kind == ReceiverKind::kHarqIndicator) {
            waiting_for = view.pending();
            indicator_from = now + settings.indicator_wait_us;
            check_due = settings.indicator_wait_us > 0;
        }
    };
    auto track = [&](int64_t now) {
        const bool blocked = deliver_next < next;
        clock.update(now, blocked, deliver_next, blocked ? cause_of(true_fate(deliver_next)) : kWaitRecovery);
    };
    // Stop waiting for everything below RX_REORD.
    auto release = [&](int64_t now) {
        for (int32_t count = deliver_next; count < reorder; ++count) {
            if (state[count] == 1) {
                deliver(count, now);
            }
        }
        deliver_next = reorder;
        deliver_consecutive(now);
        timer = kFar;
        if (deliver_next < next) {
            start_timer(now);
        }
    };
    auto can_release = [&](int64_t now) {
        if (timer == kFar) {
            return false;
        }
        if (settings.kind == ReceiverKind::kHarqIndicator) {
            return now >= indicator_from && std::all_of(waiting_for.begin(), waiting_for.end(),
                                                        [&](const auto& block) { return view.settled(block); });
        }
        if (settings.kind == ReceiverKind::kDecisionTree) {
            for (int32_t count = deliver_next; count < reorder; ++count) {
                if (state[count] == 0 && predicted_lost[count] == 0) {
                    return false;
                }
            }
            return true;
        }
        return false;
    };
    auto release_early = [&](int64_t now) {
        while (can_release(now)) {
            ++outcome.early_releases;
            release(now);
        }
    };
    auto expire = [&]() {
        const int64_t now = timer;
        outcome.expiries += clock.measured(now) ? 1 : 0;
        release(now);
        release_early(now);
        track(now);
    };
    auto after_change = [&](int64_t now) {
        if (state[deliver_next] != 0) {
            deliver_consecutive(now);
        }
        if (timer != kFar && deliver_next >= reorder) {
            timer = kFar;
        }
        if (timer == kFar && deliver_next < next) {
            start_timer(now);
        }
    };

    size_t event = 0;
    // Grants received while the indicator is still waiting may belong to the missing packets.
    auto apply_events_at = [&](int64_t now) {
        while (event < user.events.size() && user.events[event].time_us == now) {
            const UserEvent& current = user.events[event++];
            view.apply(current);
            if (timer != kFar && now <= indicator_from && current.kind == UserEventKind::kGrant && current.new_data) {
                waiting_for.push_back(view.current(current.process));
            }
        }
    };
    // Handle grants, decoding results, indicator checks and timer expiries that precede the next arrival.
    const bool reads_harq = settings.kind == ReceiverKind::kHarqIndicator;
    auto advance_to = [&](int64_t now) {
        while (true) {
            const int64_t event_time = reads_harq && event < user.events.size() ? user.events[event].time_us : kFar;
            const int64_t check_time = check_due && timer != kFar ? indicator_from : kFar;
            const int64_t time = std::min({event_time, check_time, timer});
            if (time >= now) {
                return;
            }
            if (time < timer || event_time == time || check_time == time) {
                apply_events_at(time);
                check_due = check_due && time < indicator_from;
                release_early(time);
                track(time);
            } else {
                expire();
            }
        }
    };

    std::vector<NoticeArrival> notices;
    if (settings.kind == ReceiverKind::kDiscardNotice) {
        for (const int index : decoding_order(user)) {
            if (!user.blocks[index].discard_notice.empty()) {
                notices.push_back({user.blocks[index].decoded_us, index});
            }
        }
    }
    size_t notice = 0;

    size_t position = 0;
    while (position < arrivals.size() || notice < notices.size()) {
        const int64_t arrival_time = position < arrivals.size() ? arrivals[position].time_us : kFar;
        const int64_t notice_time = notice < notices.size() ? notices[notice].time_us : kFar;
        const int64_t now = std::min(arrival_time, notice_time);
        advance_to(now);
        if (reads_harq) {
            apply_events_at(now);
        }
        for (; notice < notices.size() && notices[notice].time_us == now; ++notice) {
            for (const int32_t count : user.blocks[notices[notice].block].discard_notice) {
                if (count >= deliver_next && state[count] == 0) {
                    state[count] = 2;
                }
            }
        }
        if (settings.kind != ReceiverKind::kImmediate) {
            after_change(now);
        }
        for (; position < arrivals.size() && arrivals[position].time_us == now; ++position) {
            const int32_t count = arrivals[position].count;
            if (settings.kind == ReceiverKind::kImmediate) {
                deliver(count, now);
                continue;
            }
            if (count < deliver_next || state[count] == 1) {
                continue;
            }
            state[count] = 1;
            next = std::max(next, count + 1);
            after_change(now);
        }
        if (settings.kind != ReceiverKind::kImmediate) {
            release_early(now);
            track(now);
        }
    }
    advance_to(kFar);
    return outcome;
}

}  // namespace synnetqos
