#include "radio_link.hpp"

#include <algorithm>
#include <cmath>
#include <functional>

namespace synnetqos {

namespace {

constexpr double kPi = 3.141592653589793;
constexpr double kLightSpeed = 299792458.0;
constexpr int kStrongNeighbours = 6;

// Street-canyon urban microcell of TR 38.901, Tables 7.4.1-1 and 7.4.2-1.
double line_of_sight_probability(double ground_distance) {
    if (ground_distance <= 18.0) {
        return 1.0;
    }
    const double near_share = 18.0 / ground_distance;
    return near_share + std::exp(-ground_distance / 36.0) * (1.0 - near_share);
}

double path_loss_db(double ground_distance, bool line_of_sight, const RadioSettings& s) {
    const double height_difference = s.base_height_m - s.user_height_m;
    const double distance = std::hypot(ground_distance, height_difference);
    const double breakpoint =
        4.0 * (s.base_height_m - 1.0) * (s.user_height_m - 1.0) * s.carrier_ghz * 1e9 / kLightSpeed;
    double loss = 32.4 + 21.0 * std::log10(distance) + 20.0 * std::log10(s.carrier_ghz);
    if (ground_distance > breakpoint) {
        loss = 32.4 + 40.0 * std::log10(distance) + 20.0 * std::log10(s.carrier_ghz) -
               9.5 * std::log10(breakpoint * breakpoint + height_difference * height_difference);
    }
    if (line_of_sight) {
        return loss;
    }
    const double blocked =
        35.3 * std::log10(distance) + 22.4 + 21.3 * std::log10(s.carrier_ghz) - 0.3 * (s.user_height_m - 1.5);
    return std::max(loss, blocked);
}

// Horizontal sector pattern of TR 38.901 Table 7.3-1 with an 8 dBi element.
double sector_gain_db(double angle) {
    while (angle > kPi) {
        angle -= 2.0 * kPi;
    }
    while (angle < -kPi) {
        angle += 2.0 * kPi;
    }
    const double degrees = angle * 180.0 / kPi;
    return 8.0 - std::min(12.0 * (degrees / 65.0) * (degrees / 65.0), 30.0);
}

}  // namespace

double to_db(double linear) { return 10.0 * std::log10(linear); }

double from_db(double decibels) { return std::pow(10.0, decibels / 10.0); }

double half_error_snr_db(int mcs, const RadioSettings& s) {
    return to_db(std::pow(2.0, kSpectralEfficiency[mcs] / s.efficiency_loss) - 1.0);
}

double block_error_rate(double snr_db, int mcs, const RadioSettings& s) {
    return 1.0 / (1.0 + std::exp(s.error_slope_per_db * (snr_db - half_error_snr_db(mcs, s))));
}

int choose_mcs(double snr_db, double target_error_rate, const RadioSettings& s) {
    const double margin = std::log(1.0 / target_error_rate - 1.0) / s.error_slope_per_db;
    int best = 0;
    for (int mcs = 0; mcs < static_cast<int>(kSpectralEfficiency.size()); ++mcs) {
        if (half_error_snr_db(mcs, s) + margin <= snr_db) {
            best = mcs;
        }
    }
    return best;
}

UserLink place_user(RandomStream& random, const RadioSettings& s) {
    // Nineteen three-sector sites on a hexagonal grid. The user stands in the centre hexagon.
    std::vector<std::pair<double, double>> sites;
    for (int q = -2; q <= 2; ++q) {
        for (int r = -2; r <= 2; ++r) {
            if (std::abs(q + r) <= 2) {
                sites.emplace_back(s.site_distance_m * (q + 0.5 * r), s.site_distance_m * (std::sqrt(3.0) / 2.0) * r);
            }
        }
    }
    const double inner_radius = s.site_distance_m / 2.0;
    const double outer_radius = s.site_distance_m / std::sqrt(3.0);
    double x = 0.0;
    double y = 0.0;
    while (true) {
        x = (2.0 * random.uniform() - 1.0) * inner_radius;
        y = (2.0 * random.uniform() - 1.0) * outer_radius;
        const bool inside = std::abs(x) * 0.5 + std::abs(y) * std::sqrt(3.0) / 2.0 <= inner_radius;
        if (inside && std::hypot(x, y) >= 10.0) {
            break;
        }
    }

    // The user attaches to the sector it receives best.
    UserLink link;
    std::vector<double> neighbours;
    double best = 0.0;
    for (const auto& [site_x, site_y] : sites) {
        const double dx = x - site_x;
        const double dy = y - site_y;
        const double ground = std::max(std::hypot(dx, dy), 10.0);
        const bool line_of_sight = random.chance(line_of_sight_probability(ground));
        const double shadowing = (line_of_sight ? 4.0 : 7.82) * random.normal();
        const double loss = path_loss_db(ground, line_of_sight, s) + shadowing;
        for (int sector = 0; sector < 3; ++sector) {
            const double pointing = kPi / 6.0 + sector * 2.0 * kPi / 3.0;
            const double gain = sector_gain_db(std::atan2(dy, dx) - pointing);
            const double received = from_db(s.transmit_power_dbm + gain - loss);
            if (received > best) {
                if (best > 0.0) {
                    neighbours.push_back(best);
                }
                best = received;
                link.line_of_sight = line_of_sight;
                link.distance_m = ground;
            } else {
                neighbours.push_back(received);
            }
        }
    }
    std::sort(neighbours.begin(), neighbours.end(), std::greater<>());
    link.signal_mw = best * from_db(s.beam_gain_db) / s.layers;
    link.strong_neighbours_mw.assign(neighbours.begin(), neighbours.begin() + kStrongNeighbours);
    for (size_t i = kStrongNeighbours; i < neighbours.size(); ++i) {
        link.other_neighbours_mw += neighbours[i] * s.neighbour_activity;
    }
    link.noise_mw = from_db(-174.0 + 10.0 * std::log10(s.bandwidth_mhz * 1e6) + s.noise_figure_db);
    return link;
}

FadingProcess::FadingProcess(RandomStream& random, const RadioSettings& s, double step_seconds)
    : subbands_(std::max(1, static_cast<int>(std::lround(s.bandwidth_mhz / s.subband_mhz)))),
      branches_(s.branches),
      gain_(subbands_) {
    const double doppler_hz = s.speed_kmh / 3.6 * s.carrier_ghz * 1e9 / kLightSpeed;
    const int processes = subbands_ * branches_;
    phasor_.reserve(processes * kSinusoids);
    rotation_.reserve(processes * kSinusoids);
    for (int process = 0; process < processes; ++process) {
        const double offset = random.uniform();
        for (int k = 0; k < kSinusoids; ++k) {
            const double arrival = 2.0 * kPi * (k + offset) / kSinusoids;
            const double phase = 2.0 * kPi * random.uniform();
            phasor_.push_back(std::polar(1.0 / std::sqrt(static_cast<double>(kSinusoids)), phase));
            rotation_.push_back(std::polar(1.0, 2.0 * kPi * doppler_hz * std::cos(arrival) * step_seconds));
        }
    }
    refresh();
}

void FadingProcess::advance() {
    for (size_t i = 0; i < phasor_.size(); ++i) {
        const double re = phasor_[i].real() * rotation_[i].real() - phasor_[i].imag() * rotation_[i].imag();
        const double im = phasor_[i].real() * rotation_[i].imag() + phasor_[i].imag() * rotation_[i].real();
        phasor_[i] = {re, im};
    }
    refresh();
}

void FadingProcess::refresh() {
    size_t index = 0;
    for (int subband = 0; subband < subbands_; ++subband) {
        double total = 0.0;
        for (int branch = 0; branch < branches_; ++branch) {
            double re = 0.0;
            double im = 0.0;
            for (int k = 0; k < kSinusoids; ++k, ++index) {
                re += phasor_[index].real();
                im += phasor_[index].imag();
            }
            total += re * re + im * im;
        }
        gain_[subband] = total;
    }
}

double effective_snr(const std::vector<double>& subband_gain, double signal_mw,
                     const std::vector<double>& interference_mw) {
    double information = 0.0;
    const size_t subbands = subband_gain.size();
    for (size_t i = 0; i < subbands; ++i) {
        const double interference = interference_mw[i * interference_mw.size() / subbands];
        information += std::log2(1.0 + subband_gain[i] * signal_mw / interference);
    }
    return std::pow(2.0, information / static_cast<double>(subbands)) - 1.0;
}

}  // namespace synnetqos
