// Path loss, interference, fading, link adaptation and block errors.
#pragma once

#include <array>
#include <complex>
#include <vector>

#include "random_streams.hpp"

namespace synnetqos {

struct RadioSettings {
    double carrier_ghz = 3.5;
    double bandwidth_mhz = 100.0;
    double transmit_power_dbm = 44.0;
    double beam_gain_db = 9.0;  // serving beam over the element pattern, neighbour beams point elsewhere
    double noise_figure_db = 9.0;
    double site_distance_m = 200.0;
    double base_height_m = 10.0;
    double user_height_m = 1.5;
    double neighbour_activity = 0.5;  // share of the time a neighbour sector uses a part of its band
    double neighbour_on_slots = 4.0;  // mean length of a neighbour transmission in slots
    int neighbour_band_parts = 4;     // parts of the band that a neighbour schedules independently
    double speed_kmh = 3.0;
    double subband_mhz = 5.0;
    int layers = 2;                   // layers per user, sharing the transmit power equally
    int branches = 3;                 // independent branches left per layer, four antennas minus one per other layer
    double efficiency_loss = 0.75;    // share of Shannon spectral efficiency reached by the code
    double error_slope_per_db = 3.0;  // slope of the logistic block error curve
};

// TS 38.214 Table 5.1.3.1-2, bits per resource element.
inline constexpr std::array<double, 28> kSpectralEfficiency = {
    0.2344, 0.3770, 0.6016, 0.8770, 1.1758, 1.4766, 1.6953, 1.9141, 2.1602, 2.4063, 2.5703, 2.7305, 3.0293, 3.3223,
    3.6094, 3.9023, 4.2129, 4.5234, 4.8164, 5.1152, 5.3320, 5.5547, 5.8906, 6.2266, 6.5703, 6.9141, 7.1602, 7.4063};

double to_db(double linear);
double from_db(double decibels);

// SNR at which a block sent with this MCS fails half of the time.
double half_error_snr_db(int mcs, const RadioSettings& settings);

double block_error_rate(double snr_db, int mcs, const RadioSettings& settings);

// Highest MCS whose predicted block error rate stays at or below the target.
int choose_mcs(double snr_db, double target_error_rate, const RadioSettings& settings);

// Large-scale radio conditions of one user. Powers are received milliwatts.
struct UserLink {
    double distance_m = 0.0;
    bool line_of_sight = false;
    double signal_mw = 0.0;
    std::vector<double> strong_neighbours_mw;
    double other_neighbours_mw = 0.0;
    double noise_mw = 0.0;
};

UserLink place_user(RandomStream& random, const RadioSettings& settings);

// Rayleigh fading per subband and branch from a sum of sinusoids (Clarke model).
class FadingProcess {
  public:
    FadingProcess(RandomStream& random, const RadioSettings& settings, double step_seconds);
    void advance();
    // Combined gain of every subband, mean equal to the number of branches.
    const std::vector<double>& subband_gain() const { return gain_; }

  private:
    static constexpr int kSinusoids = 8;
    void refresh();
    int subbands_;
    int branches_;
    std::vector<std::complex<double>> phasor_;
    std::vector<std::complex<double>> rotation_;
    std::vector<double> gain_;
};

// SNR of a flat channel that carries the same mutual information as the subbands.
// The interference powers cover equal parts of the band.
double effective_snr(const std::vector<double>& subband_gain, double signal_mw,
                     const std::vector<double>& interference_mw);

}  // namespace synnetqos
