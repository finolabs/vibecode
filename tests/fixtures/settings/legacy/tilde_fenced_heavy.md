# Host config

## Machine rules

Prose the reader ignores.

~~~
## Heavy jobs

- Load limit: 12.5
- Memory minimum GB: 8
- Memory window seconds: 900
- Swap-out limit MB per second: 0
- Wait cap minutes: 720
- Max job minutes: 1
- Heavy-job gate: on
- Heavy command: make test
- Load guard: on
- Load guard limit: 6
- Load guard minutes: 2
~~~
