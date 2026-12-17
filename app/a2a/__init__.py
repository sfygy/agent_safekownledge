"""A2A support for the safety-experience agent.

The five HTTP routes and SSE are mounted. A new task is answered by the
existing knowledge-base adapter. ``client.py`` is the HTTP acceptance client.
Wire models, the agent card, error bodies, the adapter, the state machine,
and the SQLite store use A2A 1.0 task states.
"""
