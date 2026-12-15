# Mathematical model (Stage 2)

Sets: T teachers, C sections, S subjects, D working days, P teaching periods (break/lunch rows are
not in P). `req(c,s)` = weekly periods required; `dbl(c,s)` = number of 2-period blocks among them.

Eligible triples `E = {(t,c,s) | subject(t)=s, c in approved_sections(t), req(c,s)>0}`  (constraints C, D)

Variables (created only for E x available teaching slots - constraints C, D, F, H are structural)
* `X[t,c,s,d,p] in {0,1}`  teacher t teaches s to c on day d, period p
* `A[t,c,s]   in {0,1}`    t is *the* teacher of (c,s)  (`sum_t A = 1`, configurable per school)
* `Y[t,c,s,d,p] in {0,1}`  a double block starts at (d,p) and covers (d,p),(d,p+1) (only if dbl(c,s)>0)

Hard constraints
| | |
|--|--|
| A | `sum_{c,s} X[t,c,s,d,p] <= 1` for every t,d,p |
| B | `sum_{t,s} X[t,c,s,d,p] <= 1` for every c,d,p |
| E | `sum_{t,d,p} X[t,c,s,d,p] = req(c,s)` for every required (c,s) - an empty sum gives `0 = req`, i.e. infeasible, never silently dropped |
| G | `sum_{c,s,p} X <= max_daily(t)` per day; `sum X <= max_weekly(t)`; any k+1 back-to-back teaching periods hold <= max_consecutive=k lessons |
| I | follows from B plus no variables on non-teaching periods; also pre-checked |
| J | `Y <= X[p]`, `Y <= X[p+1]`, `Y[p]+Y[p+1] <= 1`, `sum Y = dbl(c,s)` |
| single teacher | `sum_{d,p} X[t,c,s,d,p] <= req * A[t,c,s]`, `sum_t A[t,c,s] = 1` |

Soft goals (minimise weighted penalty) - weights and rationale in `objective_builder.py`.
Never part of the hard model, so they cannot trade against hard constraints.

## Assumptions made (inputs the brief did not specify)
1. One bell schedule for every working day (no half-day Saturday); availability rows cover partial days for teachers.
2. A teacher teaches exactly one subject (their primary subject); eligibility is per section.
3. No teacher-unavailability row = available. A row with `period = NULL` = whole day.
4. A section may have *fewer* required periods than slots (empty slots are allowed); "exactly" applies to subject requirements.
5. A double block counts as 2 of the subject's weekly periods and must be two adjacent teaching periods (never across a break).
6. Single-teacher-per-(section,subject) defaults ON (`school_settings.single_teacher_per_section_subject`).
7. Single school (no tenant id).
