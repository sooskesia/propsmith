# Security

Propsmith runs Python that an AI wrote. Here is what stands between that code and your computer.

## What protects you

1. **A strict filter.** `propsmith/guard.py` reads every script before it runs. It allows a short list of modelling tools and refuses everything else: files, other programs, the network, Blender's file and script operators, and Python's usual ways around such limits.
2. **A second check.** The Blender process checks again, and gives the script only a few basic Python functions.
3. **A separate process.** Scripts run outside the main program, and your API key isn't passed to them.
4. **A private page.** It only listens on your own computer and refuses requests from other websites.

Painting runs Propsmith's own code, never code from the AI.

## What it doesn't do

This is a filter inside Python, not a sealed box. A gap in the filter would let a script act with your user's rights. There is no known gap, but a filter like this can't be proven perfect. If you need more, run Propsmith in a virtual machine or a container.

## Reporting a problem

Please use **Security > Report a vulnerability** on this repository, not a public issue. `tests/test_guard.py` lists the tricks that are already covered.
