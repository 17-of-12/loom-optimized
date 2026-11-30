"""tools.probe -- measurement library + CLI.

Makes the three capwin-20261129 failure modes impossible by construction:
  (a) HTTP 200 on /v1/models is never residency (residency.py)
  (b) distinct prefixes in "concurrent" probe requests (session.py,
      separation.py: one prompt, byte-identical, for all requests)
  (c) an assumed warm threshold with no demonstrated separation
      (separation.py: the probe must demonstrate warm-vs-cold separation
      before reporting either, and always reports the observed spread)

See README.md for the failure modes and the structural prevention of each.
"""
