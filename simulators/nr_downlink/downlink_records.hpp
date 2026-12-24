// Records shared by the cell simulation and the receive paths. Times are integer microseconds.
#pragma once

#include <cstdint>
#include <vector>

namespace synnetqos {

constexpr int64_t kNever = -1;

// What finally happened to a packet or to a transport block.
enum class Fate : uint8_t {
    kArrived = 0,           // every byte was decoded
    kHarqExhausted = 1,     // all allowed transmissions failed
    kNackReadAsAck = 2,     // the gNB misread a NACK and freed the process
    kMissedGrantAsAck = 3,  // the user missed the grant and the gNB read the silence as an ACK
    kDiscarded = 4,         // the gNB dropped the packet when its delay budget ran out
    kUnfinished = 5         // still queued or in transmission when the run ended
};

struct Packet {
    int64_t arrival_us = 0;
    int32_t bytes = 0;
    int32_t frame = 0;
    // Filled in by the cell simulation.
    Fate fate = Fate::kUnfinished;
    int64_t complete_us = kNever;  // time at which the last missing byte was decoded
    int64_t discarded_us = kNever;
    int32_t segment_number = -1;  // RLC sequence number, used only when the packet was segmented
};

// Contiguous bytes of one packet inside a transport block. The packet index is its PDCP COUNT.
struct Segment {
    int32_t count = 0;
    int32_t offset = 0;
    int32_t bytes = 0;
};

struct TransportBlock {
    int32_t bytes = 0;
    int32_t mcs = 0;
    int32_t process = 0;
    int32_t transmissions = 0;
    int64_t first_sent_us = 0;
    int64_t decoded_us = kNever;
    int64_t released_us = kNever;  // gNB freed the HARQ process
    Fate fate = Fate::kUnfinished;
    std::vector<Segment> segments;
    std::vector<int32_t> discard_notice;  // COUNT values reported as discarded in this block
};

// Events as seen by the user equipment.
enum class UserEventKind : uint8_t { kGrant = 0, kDecoded = 1, kDecodeFailed = 2 };

struct UserEvent {
    int64_t time_us = 0;
    UserEventKind kind = UserEventKind::kGrant;
    int32_t process = 0;
    int32_t block = 0;
    bool new_data = false;
};

struct Frame {
    int64_t arrival_us = 0;
    int32_t first_count = 0;
    int32_t packets = 0;
};

struct UserRecord {
    std::vector<Frame> frames;
    std::vector<Packet> packets;
    std::vector<TransportBlock> blocks;                         // index is the order of first transmission
    std::vector<UserEvent> events;                              // sorted by time
    std::vector<std::pair<int64_t, float>> channel_quality_db;  // measured effective SNR over time
    double mean_snr_db = 0.0;
    double distance_m = 0.0;
    bool line_of_sight = false;
    int64_t first_transmissions = 0;
    int64_t failed_first_transmissions = 0;
    int64_t resource_blocks_used = 0;
    int64_t missed_grants = 0;
};

}  // namespace synnetqos
