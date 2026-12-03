"""Fixed alternating continuation of two ranked rosters."""

def alternate(raw, formal, limit):
    if limit <= 0:
        return []
    # Advance to the next unseen item on each turn, not each input rank.
    iters = [iter(raw), iter(formal)]
    result, seen = [], set()
    exhausted = [False, False]
    while not all(exhausted) and len(result) < limit:
        for i, it in enumerate(iters):
            if exhausted[i]:
                continue
            for key in it:
                if key not in seen:
                    seen.add(key)
                    result.append(key)
                    break
            else:
                exhausted[i] = True
            if len(result) == limit:
                break
    return result
