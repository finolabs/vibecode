# linkcheck

A small command line tool that checks a list of URLs and prints the status of each.

    python3 -m linkcheck urls.txt --config linkcheck.ini

## Configuration

The config file is an INI file with one `[linkcheck]` section. Every setting is optional.

| Setting | Default | Meaning |
| --- | --- | --- |
| `timeout` | `10` | Seconds to wait for each request. A positive integer. |
| `retries` | `2` | Extra attempts after a failed request. Zero or a positive integer. |
| `request_limit` | `60` | The most requests one run sends, retries included. A positive integer. Later URLs get no status. |

Run the tests with `python3 -m unittest`.
