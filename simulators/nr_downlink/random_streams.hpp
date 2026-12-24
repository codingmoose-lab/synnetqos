// Independent random streams so that one experimental factor can change
// while the draws for every other factor stay the same.
#pragma once

#include <cmath>
#include <cstdint>

namespace synnetqos {

class RandomStream {
  public:
    RandomStream(uint64_t seed, uint64_t stream) {
        uint64_t x = seed * 0x9E3779B97F4A7C15ULL + stream * 0xD1B54A32D192ED03ULL + 0x632BE59BD9B4E019ULL;
        for (auto& word : state_) {
            word = split_mix(x);
        }
    }

    // Uniform on [0, 1).
    double uniform() { return static_cast<double>(next() >> 11) * 0x1.0p-53; }

    bool chance(double probability) { return uniform() < probability; }

    double exponential(double mean) { return -mean * std::log(1.0 - uniform()); }

    // Box-Muller transform.
    double normal() {
        if (has_spare_) {
            has_spare_ = false;
            return spare_;
        }
        const double radius = std::sqrt(-2.0 * std::log(1.0 - uniform()));
        const double angle = 6.283185307179586 * uniform();
        spare_ = radius * std::sin(angle);
        has_spare_ = true;
        return radius * std::cos(angle);
    }

    double truncated_normal(double mean, double deviation, double low, double high) {
        double value = 0.0;
        do {
            value = mean + deviation * normal();
        } while (value < low || value > high);
        return value;
    }

  private:
    static uint64_t split_mix(uint64_t& x) {
        x += 0x9E3779B97F4A7C15ULL;
        uint64_t z = x;
        z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
        z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
        return z ^ (z >> 31);
    }

    static uint64_t rotate(uint64_t value, int shift) { return (value << shift) | (value >> (64 - shift)); }

    // xoshiro256**
    uint64_t next() {
        const uint64_t result = rotate(state_[1] * 5, 7) * 9;
        const uint64_t shifted = state_[1] << 17;
        state_[2] ^= state_[0];
        state_[3] ^= state_[1];
        state_[1] ^= state_[2];
        state_[0] ^= state_[3];
        state_[2] ^= shifted;
        state_[3] = rotate(state_[3], 45);
        return result;
    }

    uint64_t state_[4];
    double spare_ = 0.0;
    bool has_spare_ = false;
};

}  // namespace synnetqos
