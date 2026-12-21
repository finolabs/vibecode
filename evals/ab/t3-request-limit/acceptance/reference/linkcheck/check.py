"""Check URLs with a fetch function, honoring the config."""


def check_all(urls, config, fetch):
    """[(url, status)] for each URL; `fetch(url, timeout)` returns a status code or raises OSError."""
    results = []
    sent = 0
    for url in urls:
        status = None
        for _ in range(config.retries + 1):
            if sent >= config.request_limit:
                break
            sent += 1
            try:
                status = fetch(url, config.timeout)
                break
            except OSError:
                continue
        results.append((url, status))
    return results
