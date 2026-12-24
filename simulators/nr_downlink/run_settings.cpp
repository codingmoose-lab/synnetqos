#include "run_settings.hpp"

#include <cmath>
#include <fstream>
#include <functional>
#include <map>
#include <sstream>
#include <stdexcept>

namespace synnetqos {

namespace {

std::string trim(const std::string& text) {
    const auto first = text.find_first_not_of(" \t\r");
    if (first == std::string::npos) {
        return "";
    }
    return text.substr(first, text.find_last_not_of(" \t\r") - first + 1);
}

double number(const std::string& key, const std::string& value) {
    size_t used = 0;
    double result = 0.0;
    try {
        result = std::stod(value, &used);
    } catch (const std::exception&) {
        used = 0;
    }
    if (used == 0 || used != value.size()) {
        throw std::invalid_argument("Setting '" + key + "' needs a number, got '" + value + "'");
    }
    return result;
}

}  // namespace

ReceiverSettings parse_receiver(const std::string& text) {
    static const std::map<std::string, ReceiverKind> kinds = {
        {"rlc_reordering", ReceiverKind::kRlcReordering}, {"pdcp_reordering", ReceiverKind::kPdcpReordering},
        {"immediate", ReceiverKind::kImmediate},          {"discard_notice", ReceiverKind::kDiscardNotice},
        {"harq_indicator", ReceiverKind::kHarqIndicator}, {"decision_tree", ReceiverKind::kDecisionTree},
        {"fate_known", ReceiverKind::kFateKnown}};
    std::istringstream words(text);
    std::string kind;
    double timer_ms = 0.0;
    if (!(words >> kind >> timer_ms) || !kinds.contains(kind) || timer_ms < 0.0) {
        throw std::invalid_argument("A receiver line needs a known kind and a timer in milliseconds, got '" + text +
                                    "'");
    }
    ReceiverSettings receiver;
    receiver.name = kind;
    receiver.kind = kinds.at(kind);
    receiver.timer_us = std::llround(timer_ms * 1000.0);
    std::string option;
    while (words >> option) {
        if (option == "numbered_at_transmission") {
            receiver.numbered_at_transmission = true;
            receiver.name += "_numbered_at_transmission";
        } else if (option.starts_with("wait=") && receiver.kind == ReceiverKind::kHarqIndicator) {
            receiver.indicator_wait_us = std::llround(number("wait", option.substr(5)) * 1000.0);
            receiver.name += "_after_wait";
        } else if (option.starts_with("above=") && receiver.kind == ReceiverKind::kDecisionTree) {
            receiver.release_above = number("above", option.substr(6));
        } else {
            throw std::invalid_argument("Unknown receiver option '" + option + "'");
        }
    }
    return receiver;
}

ReleaseTree read_release_tree(const std::string& path) {
    std::ifstream file(path);
    if (!file) {
        throw std::runtime_error("Cannot open the release tree " + path);
    }
    ReleaseTree tree;
    std::string line;
    while (std::getline(file, line)) {
        line = trim(line.substr(0, line.find('#')));
        if (line.empty()) {
            continue;
        }
        std::istringstream words(line);
        int feature = 0;
        int left = 0;
        int right = 0;
        double threshold = 0.0;
        double share = 0.0;
        if (!(words >> feature >> threshold >> left >> right >> share)) {
            throw std::runtime_error("Unreadable node in " + path + ": '" + line + "'");
        }
        tree.feature.push_back(feature);
        tree.threshold.push_back(threshold);
        tree.left.push_back(left);
        tree.right.push_back(right);
        tree.lost_share.push_back(share);
    }
    if (tree.empty()) {
        throw std::runtime_error("The release tree " + path + " has no nodes");
    }
    return tree;
}

RunSettings read_settings(const std::string& path) {
    std::ifstream file(path);
    if (!file) {
        throw std::runtime_error("Cannot open the settings file " + path);
    }
    RunSettings run;
    CellSettings& cell = run.cell;
    std::map<std::string, std::function<void(const std::string&, const std::string&)>> readers;
    auto real = [&](const std::string& key, double& target) {
        readers[key] = [&target](const std::string& k, const std::string& v) { target = number(k, v); };
    };
    auto whole = [&](const std::string& key, int& target) {
        readers[key] = [&target](const std::string& k, const std::string& v) {
            const double value = number(k, v);
            if (value != std::floor(value)) {
                throw std::invalid_argument("Setting '" + k + "' needs a whole number, got '" + v + "'");
            }
            target = static_cast<int>(value);
        };
    };
    auto text = [&](const std::string& key, std::string& target) {
        readers[key] = [&target](const std::string&, const std::string& v) { target = v; };
    };
    text("scenario", run.scenario);
    readers["seed"] = [&](const std::string& k, const std::string& v) {
        run.seed = static_cast<uint64_t>(number(k, v));
    };
    readers["receiver"] = [&](const std::string&, const std::string& v) { run.receivers.push_back(parse_receiver(v)); };
    readers["fixed_error"] = [&](const std::string& k, const std::string& v) {
        std::istringstream words(v);
        std::string word;
        cell.fixed_error.clear();
        while (words >> word) {
            cell.fixed_error.push_back(number(k, word));
        }
    };
    readers["decode_delay_us"] = [&](const std::string& k, const std::string& v) {
        cell.decode_delay_us = std::llround(number(k, v));
    };
    real("reassembly_ms", run.reassembly_ms);
    text("release_tree", run.release_tree_file);

    whole("users", cell.users);
    real("warmup_s", cell.warmup_s);
    real("measured_s", cell.measured_s);
    real("drain_s", cell.drain_s);
    real("slot_ms", cell.slot_ms);
    text("slot_pattern", cell.slot_pattern);
    whole("resource_blocks", cell.resource_blocks);
    whole("full_slot_elements", cell.full_slot_elements);
    whole("special_slot_elements", cell.special_slot_elements);
    whole("harq_processes", cell.harq_processes);
    whole("max_transmissions", cell.max_transmissions);
    whole("feedback_delay_slots", cell.feedback_delay_slots);
    whole("scheduling_delay_slots", cell.scheduling_delay_slots);
    real("target_error_rate", cell.target_error_rate);
    real("link_margin_step_db", cell.link_margin_step_db);
    whole("quality_period_slots", cell.quality_period_slots);
    whole("quality_delay_slots", cell.quality_delay_slots);
    real("missed_grant", cell.missed_grant);
    real("missed_grant_as_ack", cell.missed_grant_as_ack);
    real("nack_as_ack", cell.nack_as_ack);
    real("ack_as_nack", cell.ack_as_nack);
    text("scheduler", cell.scheduler);
    whole("users_per_slot", cell.users_per_slot);
    real("delay_budget_ms", cell.delay_budget_ms);
    real("discard_ms", cell.discard_ms);
    whole("header_bytes", cell.header_bytes);

    text("traffic", cell.traffic.kind);
    real("rate_mbps", cell.traffic.rate_mbps);
    real("frames_per_second", cell.traffic.frames_per_second);
    real("frame_size_deviation", cell.traffic.size_deviation);
    real("frame_size_low", cell.traffic.size_low);
    real("frame_size_high", cell.traffic.size_high);
    real("jitter_deviation_ms", cell.traffic.jitter_deviation_ms);
    real("jitter_limit_ms", cell.traffic.jitter_limit_ms);
    whole("packet_bytes", cell.traffic.packet_bytes);
    real("packet_interval_ms", cell.traffic.packet_interval_ms);

    real("carrier_ghz", cell.radio.carrier_ghz);
    real("bandwidth_mhz", cell.radio.bandwidth_mhz);
    real("transmit_power_dbm", cell.radio.transmit_power_dbm);
    real("beam_gain_db", cell.radio.beam_gain_db);
    real("noise_figure_db", cell.radio.noise_figure_db);
    real("site_distance_m", cell.radio.site_distance_m);
    real("neighbour_activity", cell.radio.neighbour_activity);
    real("neighbour_on_slots", cell.radio.neighbour_on_slots);
    whole("neighbour_band_parts", cell.radio.neighbour_band_parts);
    real("speed_kmh", cell.radio.speed_kmh);
    whole("layers", cell.radio.layers);
    whole("branches", cell.radio.branches);

    std::string line;
    int line_number = 0;
    while (std::getline(file, line)) {
        ++line_number;
        line = trim(line.substr(0, line.find('#')));
        if (line.empty()) {
            continue;
        }
        const auto equals = line.find('=');
        const std::string key = trim(line.substr(0, equals));
        if (equals == std::string::npos || !readers.contains(key)) {
            throw std::invalid_argument(path + ", line " + std::to_string(line_number) + ": unknown setting '" + key +
                                        "'");
        }
        readers[key](key, trim(line.substr(equals + 1)));
    }
    if (cell.users < 1 || cell.max_transmissions < 1 || cell.harq_processes < 1 || cell.slot_pattern.empty()) {
        throw std::invalid_argument("users, max_transmissions, harq_processes and slot_pattern must not be empty");
    }
    if (cell.slot_pattern.find_first_not_of("DSUF") != std::string::npos ||
        cell.slot_pattern.find_first_of("UF") == std::string::npos) {
        throw std::invalid_argument("slot_pattern takes D, S, U and F and needs at least one U or F");
    }
    return run;
}

}  // namespace synnetqos
