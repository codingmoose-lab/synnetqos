// Receive paths replayed over the same decoded transport blocks.
//
// RLC reordering   LTE-type unacknowledged mode, TS 36.322 clause 5.1.2.2
// RLC reassembly   NR unacknowledged mode, TS 38.322 clause 5.2.2.2
// PDCP reordering  NR receive operation, TS 38.323 clause 5.2.2
#pragma once

#include <array>
#include <cstdint>
#include <string>
#include <vector>

#include "downlink_records.hpp"

namespace synnetqos {

enum class ReceiverKind {
    kRlcReordering,   // whole RLC units held behind a missing RLC unit
    kPdcpReordering,  // packets held behind a missing COUNT
    kImmediate,       // outOfOrderDelivery configured
    kDiscardNotice,   // PDCP reordering, discarded COUNTs reported by the gNB
    kHarqIndicator,   // PDCP reordering, released when no HARQ process can still supply the hole
    kDecisionTree,    // PDCP reordering, released when a decision tree predicts a permanent hole
    kFateKnown        // PDCP reordering that knows which packets will never arrive
};

struct ReceiverSettings {
    std::string name;
    ReceiverKind kind = ReceiverKind::kPdcpReordering;
    int64_t timer_us = 100000;
    int64_t indicator_wait_us = 0;          // HARQ indicator only: earliest release after the timer start
    double release_above = 0.5;             // decision tree only: predicted share of lost holes that triggers a release
    bool numbered_at_transmission = false;  // packets discarded in the queue never used a COUNT
};

// Why the receiver was waiting.
enum HoldCause { kWaitRecovery = 0, kWaitRadioLoss = 1, kWaitDiscard = 2, kHoldCauses = 3 };

struct ReceiverOutcome {
    std::vector<int64_t> delivered_us;           // kNever if the application never got the packet
    std::array<int64_t, kHoldCauses> held_us{};  // waiting time inside the measured interval
    int64_t holds = 0;                           // timer starts inside the measured interval
    int64_t expiries = 0;
    int64_t early_releases = 0;
    int64_t out_of_order = 0;
};

struct PacketArrival {
    int64_t time_us;
    int32_t count;
};

// A run of missing COUNT values, recorded when a later packet reveals it.
struct Hole {
    int64_t detected_us = 0;
    int32_t first_count = 0;
    int32_t missing_packets = 0;
    int32_t pending_processes = 0;
    int32_t most_grants = 0;         // largest number of grants among pending blocks
    double oldest_pending_ms = 0.0;  // age of the oldest pending block
    double silence_before_ms = 0.0;
    int32_t recent_holes = 0;        // holes revealed in the previous 100 ms
    double quality_offset_db = 0.0;  // last measured SNR minus the running mean
    int32_t last_mcs = 0;
    // Outcome, unknown to the receiver at detection.
    Fate fate = Fate::kUnfinished;
    int64_t filled_us = kNever;
    int32_t frame = 0;  // frame of the first missing packet
};

// Binary decision tree stored as parallel arrays. Leaves carry feature index -1.
struct ReleaseTree {
    std::vector<int> feature;
    std::vector<double> threshold;
    std::vector<int> left;
    std::vector<int> right;
    std::vector<double> lost_share;
    bool empty() const { return feature.empty(); }
    double predict(const std::array<double, 8>& values) const;
};

std::array<double, 8> hole_features(const Hole& hole);

// NR RLC UM. Complete packets leave at once, segments wait for their packet or for t-Reassembly.
std::vector<PacketArrival> reassemble_nr(const UserRecord& user, int64_t reassembly_us);

std::vector<Hole> find_holes(const UserRecord& user, const std::vector<PacketArrival>& arrivals,
                             bool numbered_at_transmission);

ReceiverOutcome run_receiver(const ReceiverSettings& settings, const UserRecord& user,
                             const std::vector<PacketArrival>& arrivals, const ReleaseTree& tree,
                             int64_t measured_from_us, int64_t measured_until_us);

}  // namespace synnetqos
