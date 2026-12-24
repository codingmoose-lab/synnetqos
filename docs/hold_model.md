# Derivation of the hold expressions

This page works out the equations of the closed form step by step. `src/synnetqos/hold_model.py` implements them, and `tests/test_hold_model.py` compares them with direct counting.

## Terms

| Symbol | Meaning |
|---|---|
| $T$ | reordering timer |
| $\lambda$ | rate of permanent holes, that is, runs of missing numbers that are never filled |
| $\sigma$ | slack of a packet, the time from its decoding to its deadline |
| $P$ | interval between video frames |
| $X$ | time from the detection of a permanent hole to the first deadline that the hole can still affect |
| $R$ | time in which HARQ fills a recoverable hole |
| $\nu_\mathrm{r}, \nu_\mathrm{p}$ | recoverable and permanent holes per frame |

The receiver starts the timer when a packet arrives behind a hole and remembers the highest number received so far. At the expiry it gives up all missing numbers up to that point, delivers what is complete, and starts the timer again if a newer hole is left.

## Holds per second

Let permanent holes appear as a Poisson process with rate $\lambda$. The first hole after a quiet period starts a hold of length $T$. The hold is followed directly by another one if at least one hole appears before the expiry, which has the probability $1-e^{-\lambda T}$. All holes detected during one hold share the next one. The number $N$ of holds in a row is therefore geometric,

$$\Pr(N=k)=(1-q)^{k-1}q,\qquad q=e^{-\lambda T},\qquad \mathrm{E}[N]=e^{\lambda T}.$$

After the last hold of a row the receiver waits for the next hole, on average for $\frac{1}{\lambda}$. A row and the quiet period behind it form a renewal cycle with $\mathrm{E}[N]$ holds and the mean length $T\,\mathrm{E}[N]+\frac{1}{\lambda}$. The number of holds per second is

$$h(T)=\frac{\mathrm{E}[N]}{T\,\mathrm{E}[N]+\frac{1}{\lambda}}=\frac{\lambda}{e^{-\lambda T}+\lambda T},$$

and the share of time on hold is $\rho(T)=T\,h(T)$.

## Silences of exactly one timer

Between two expiries of one row nothing reaches the application, so the application sees a silence of exactly $T$. In a row of $N$ holds this happens $N-1$ times. With $\mathrm{E}[N]-1=\mathrm{E}[N](1-q)$, the rate of these silences is

$$s(T)=h(T)\left(1-e^{-\lambda T}\right).$$

## Late packets of a steady flow

A packet that is decoded during a hold finds a time $r$ left on the timer, and $r$ is uniform on $(0,T)$ for a steady flow. The timer has been running for $T-r$.

- If no hole appeared in this time, with probability $e^{-\lambda(T-r)}$, the packet leaves at the expiry and has waited for $r$.
- Otherwise it lies behind a newer hole and leaves at the end of the next hold, after $r+T$.

The packet is late if its wait exceeds the slack $\sigma$. The share of time on hold is $\rho(T)$, so the share of late packets is

$$L(T)=\frac{\rho(T)}{T}\int_0^T\left[\mathbf 1\{r>\sigma\}\,e^{-\lambda(T-r)}+\mathbf 1\{r>\sigma-T\}\left(1-e^{-\lambda(T-r)}\right)\right]\mathrm{d}r .$$

The second indicator is one wherever the first one is. Sorting the terms gives

$$L(T)=\frac{\rho(T)}{T}\left[(T-\sigma)^{+}+\int_{(\sigma-T)^{+}}^{\min(\sigma,T)}\left(1-e^{-\lambda(T-r)}\right)\mathrm{d}r\right].$$

No packet waits longer than $2T$, so $L(T)=0$ for $2T\le\sigma$. For small $\lambda$ and $T>\sigma$ the share approaches $\lambda(T-\sigma)$.

## Video frames

Let a permanent hole be detected at time zero. The deadlines that it can still affect lie at $X, X+P, X+2P,\dots$ A frame is late if its deadline comes before the expiry. The number of late frames is the number of $i\ge0$ with $X+iP<T$, and its mean is

$$n(T)=\sum_{i\ge0}\Pr(X<T-iP).$$

This is the mean of $\left\lceil\frac{T-X}{P}\right\rceil$ for $T>X$. If the position of the last deadline within the frame interval is close to uniform, $n(T)\approx\frac{T-\mathrm{E}[X]}{P}+\frac{1}{2}$.

A recoverable hole costs its own frame if $R>T$, because the receiver has given up its numbers when the packets arrive. The share of frames lost to the timer is

$$A(T)=\nu_\mathrm{r}\Pr(R>T)+\nu_\mathrm{p}\,n(T).$$

Two effects are left out. Holds that overlap are counted one by one, so a frame behind two holes can count twice. The wait behind a recoverable hole, which ends after $R$, is taken to be short enough for the frames behind it.

## Bounds

**No receive path delivers more frames on time than immediate delivery.** Immediate delivery hands over each packet when its last byte has been decoded. Any other path hands it over at that time, later or never. The last packet of a frame therefore never reaches the application earlier than under immediate delivery. `tests/test_stored_results.py` checks this for every stored cell.

**A timer can be free of loss.** If every recoverable hole is filled within $R_{\max}$, every permanent hole has $X\ge X_{\min}$ and no two holds overlap, then $A(T)=0$ for $R_{\max}\le T\le X_{\min}$. With at most $M$ transmissions, a HARQ round trip of at most $D$, a delay budget $B$ and a first block decoded $d$ after the arrival of its frame, the interval is about $(M-1)D<T<B-d$.

## Threshold of the decision tree

Let $p$ be the estimated probability that a new hole is permanent. Let $c$ be the share of recoverable holes whose own frame would still be on time. Releasing the hole at once costs $(1-p)\,c$ frames on average, and waiting for the timer costs $p\,n(T)$ frames. Releasing is better if

$$p>\frac{c}{c+n(T)}.$$
