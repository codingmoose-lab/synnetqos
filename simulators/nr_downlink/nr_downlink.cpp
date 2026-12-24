// Simulates one NR downlink cell and replays receive paths over the decoded transport blocks.
//
//   nr_downlink OUTPUT_DIRECTORY [--holes] [--deliveries] [--silences] SETTINGS [SETTINGS ...]
#include <exception>
#include <iostream>
#include <string>
#include <vector>

#include "run_report.hpp"

int main(int argc, char** argv) {
    std::string directory;
    std::vector<std::string> settings;
    bool holes = false;
    bool deliveries = false;
    bool silences = false;
    for (int i = 1; i < argc; ++i) {
        const std::string word = argv[i];
        if (word == "--holes") {
            holes = true;
        } else if (word == "--deliveries") {
            deliveries = true;
        } else if (word == "--silences") {
            silences = true;
        } else if (directory.empty()) {
            directory = word;
        } else {
            settings.push_back(word);
        }
    }
    if (settings.empty()) {
        std::cerr
            << "Usage: nr_downlink OUTPUT_DIRECTORY [--holes] [--deliveries] [--silences] SETTINGS [SETTINGS ...]\n";
        return 2;
    }
    try {
        synnetqos::OutputTables tables(directory, holes, deliveries, silences);
        for (const std::string& path : settings) {
            const synnetqos::RunSettings run = synnetqos::read_settings(path);
            synnetqos::ReleaseTree tree;
            if (!run.release_tree_file.empty()) {
                tree = synnetqos::read_release_tree(run.release_tree_file);
            }
            for (const auto& receiver : run.receivers) {
                if (receiver.kind == synnetqos::ReceiverKind::kDecisionTree && tree.empty()) {
                    throw std::invalid_argument(path + ": the decision_tree receiver needs release_tree");
                }
            }
            tables.add(run, synnetqos::simulate_cell(run.cell, run.seed), tree);
        }
    } catch (const std::exception& error) {
        std::cerr << "nr_downlink: " << error.what() << "\n";
        return 1;
    }
    return 0;
}
