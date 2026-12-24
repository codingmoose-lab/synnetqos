// Text settings of one run: "key = value" lines, "#" starts a comment, "receiver" may repeat.
#pragma once

#include <string>
#include <vector>

#include "downlink_cell.hpp"
#include "receive_paths.hpp"

namespace synnetqos {

struct RunSettings {
    CellSettings cell;
    uint64_t seed = 1;
    std::string scenario = "run";
    double reassembly_ms = 40.0;
    std::string release_tree_file;
    std::vector<ReceiverSettings> receivers;
};

RunSettings read_settings(const std::string& path);
ReceiverSettings parse_receiver(const std::string& text);
ReleaseTree read_release_tree(const std::string& path);

}  // namespace synnetqos
