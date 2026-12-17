import time, statistics

def run(method, n=200, T=0.050):
    stamps = []
    next_t = time.perf_counter()
    for _ in range(n):
        stamps.append(time.perf_counter())
        if method == "naive":
            time.sleep(T)
        else:
            next_t += T
            d = next_t - time.perf_counter()
            if d > 0:
                time.sleep(d)
    iv = [(b - a) * 1000 for a, b in zip(stamps, stamps[1:])]
    total = (stamps[-1] - stamps[0]) * 1000
    print(f"{method:8s} mean={statistics.mean(iv):.3f} ms  "
          f"max={max(iv):.3f}  min={min(iv):.3f}  "
          f"total drift={total - (n - 1) * T * 1000:+.1f} ms")

run("naive")
run("deadline")