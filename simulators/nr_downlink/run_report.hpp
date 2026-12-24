// Per-user, per-receiver and per-hole output tables.
#pragma once

#include <cstdio>
#include <string>
#include <vector>

#include "downlink_cell.hpp"
#include "receive_paths.hpp"
#include "run_settings.hpp"

namespace synnetqos {

// What happened to a frame, checked in this order.
struct FrameCounts {
    int64_t frames = 0;
    int64_t on_time = 0;
    int64_t lost_on_radio = 0;  // a packet was lost over the air
    int64_t discarded = 0;      // a packet was dropped by the gNB
    int64_t late_on_radio = 0;  // the last packet was decoded after the delay budget
    int64_t given_up = 0;       // decoded in time, but the receiver no longer accepted a packet
    int64_t held = 0;           // decoded in time and handed over after the delay budget
};

FrameCounts count_frames(const UserRecord& user, const ReceiverOutcome& outcome, int64_t budget_us, int64_t from,
                         int64_t until, std::vector<double>* delays_ms);

class OutputTables {
  public:
    // Tables with an empty path are not written.
    OutputTables(const std::string& directory, bool holes, bool deliveries, bool silences);
    ~OutputTables();
    OutputTables(const OutputTables&) = delete;
    OutputTables& operator=(const OutputTables&) = delete;

    void add(const RunSettings& run, const CellRecord& cell, const ReleaseTree& tree);

  private:
    std::FILE* users_ = nullptr;
    std::FILE* receivers_ = nullptr;
    std::FILE* holes_ = nullptr;
    std::FILE* deliveries_ = nullptr;
    std::FILE* silences_ = nullptr;
};

}  // namespace synnetqos
