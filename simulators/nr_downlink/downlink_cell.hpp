// Slot-level downlink of one NR sector: traffic, PDCP discard, RLC UM segmentation, scheduling and HARQ.
#pragma once

#include <string>
#include <vector>

#include "downlink_records.hpp"
#include "radio_link.hpp"

namespace synnetqos {

struct TrafficSettings {
    std::string kind = "video";  // "video" sends frames, "constant" sends one packet per interval
    double rate_mbps = 30.0;
    double frames_per_second = 60.0;
    double size_deviation = 0.105;  // relative to the mean frame size
    double size_low = 0.5;
    double size_high = 1.5;
    double jitter_deviation_ms = 2.0;
    double jitter_limit_ms = 4.0;
    int packet_bytes = 1400;
    double packet_interval_ms = 2.0;  // constant traffic only
};

struct CellSettings {
    RadioSettings radio;
    TrafficSettings traffic;
    int users = 4;
    double warmup_s = 1.0;
    double measured_s = 20.0;
    double drain_s = 0.4;
    double slot_ms = 0.5;
    std::string slot_pattern = "DDDSU";  // downlink, special and uplink slots, "F" carries both directions
    int resource_blocks = 273;
    int full_slot_elements = 132;  // data resource elements per resource block
    int special_slot_elements = 84;
    int harq_processes = 16;
    int max_transmissions = 4;
    int feedback_delay_slots = 1;
    int scheduling_delay_slots = 2;
    int64_t decode_delay_us = 360;
    double target_error_rate = 0.1;
    double link_margin_step_db = 0.5;
    int quality_period_slots = 10;
    int quality_delay_slots = 4;
    double missed_grant = 0.01;
    double missed_grant_as_ack = 0.01;
    double nack_as_ack = 0.001;
    double ack_as_nack = 0.01;
    std::string scheduler = "delay";  // "delay", "proportional" or "round_robin"
    int users_per_slot = 8;
    double delay_budget_ms = 10.0;
    double discard_ms = 10.0;         // zero switches the discard off
    int header_bytes = 7;             // MAC, RLC and PDCP headers of one packet or segment
    std::vector<double> fixed_error;  // block error rate per transmission, replaces the radio model
};

struct CellRecord {
    std::vector<UserRecord> users;
    int64_t measured_from_us = 0;
    int64_t measured_until_us = 0;
    int64_t end_us = 0;
    double resource_use = 0.0;  // share of downlink resource blocks carrying data
};

CellRecord simulate_cell(const CellSettings& settings, uint64_t seed);

}  // namespace synnetqos
