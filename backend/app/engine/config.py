"""Tunable constants for the Plan Readiness engine. Every number here is documented in 01_PARAMETERS.md."""

# Survival models (supplier lead time, approval wait, quality-check wait)
HORIZON_DAYS = 400          # longest duration tracked; anything beyond counts as "not arriving"
MIN_AT_RISK = 15            # a supplier needs >= 15 PO lines still open at this age to use its own history
MIN_EVENTS = 5              # ...and >= 5 of them must have actually completed after this age

# Monte Carlo
N_SIMS = 500                # simulated futures per run
SEED = 7                    # fixed so the same as-of date always gives the same numbers on every screen

# What to assume for needed quantity that has no PO at all
#   "zero"          -> cannot arrive (nobody has ordered it)
#   "raise_today"   -> a PO raised today, with real approval wait + supplier lead time
#   "learned_delay" -> a PO raised after the usual delay seen in history (learned only from data
#                      before the as-of date), then approval wait + supplier time  [IN USE: decision
#                      after back-test run 1; see 03_BACKTEST.md]
UNCOVERED_MODE = "learned_delay"
# POs already older than every recorded lead time: "never" = counted as not arriving (0%);
# "learned" = timed from how such POs went before the as-of date (see learn_stale, 03_BACKTEST.md).
STALE_MODE = "learned"     # kept after the 1 Dec test (03_BACKTEST.md)

# Owners (taken from Destila's own Value Chain Inbox: who owns which stage)
OWNER_APPROVAL = "P07"      # Manish Gupta, purchase head: approvals and raising POs
OWNER_QC = "P14"            # Anjali Verma, IQC inspector
OWNER_BOM = "P11"           # Tarun Joshi, NPD head

INF_DAY = 10**6             # "never" in day offsets

# Part of the cache key: bump when the scoring maths change, so stored results are recalculated.
ENGINE_VERSION = "1.5.1"   # 1.5.1: results re-stored for new labels only (top-up POs), numbers unchanged; 1.5: learned rule for POs past every lead time; 1.4: what waiting costs; 1.1: finished months = what was built; 1.2: deadlines, ready dates, supplier spread
