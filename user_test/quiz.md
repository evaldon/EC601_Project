# Hosting Capacity Labs: Quick Quiz

**Before** you start the lab, answer all 6 questions. **After** the lab, answer the same 6 questions again on a fresh copy.
Don't look anything up. "I don't know" is a fine answer: circle **d**.

Name or ID: ____________  Before / After (circle one)  Lab(s) completed: 1  2  3

---

**1. (Lab 1)** You connect a large solar system near the end of a distribution feeder on a sunny, low-load afternoon. The voltage at that spot will most likely:
- a) drop
- b) rise
- c) stay the same
- d) I don't know

**2. (Lab 1)** A single-phase cable rated 165 A at about 2.4 kV (line-to-neutral) connects a bus to the rest of the feeder. Roughly how much solar can that bus export through the cable?
- a) about 40 kW
- b) about 400 kW
- c) about 4,000 kW
- d) I don't know

**3. (Lab 2)** A bus's solar is limited because a cable reaches 100% of its current rating. Setting the inverter to absorb reactive power (0.95 power factor) will make that bus's hosting capacity:
- a) higher
- b) lower
- c) no different
- d) I don't know

**4. (Lab 2)** A voltage regulator's tap position at 11:30 a.m. depends on:
- a) only the load and solar at 11:30
- b) the load and solar at 11:30 and earlier that morning
- c) only the time of day
- d) I don't know

**5. (Lab 3)** A battery sized at half the solar's power rating, 4 hours of storage, starts the day half full and charges from the solar as soon as the sun rises. On a clear June day, at noon it will most likely be:
- a) still charging
- b) already full
- c) empty
- d) I don't know

**6. (Lab 3)** An inverter is limited to 70% of its panels' rating (an export limit). On a clear summer day, roughly what share of the day's solar energy is thrown away?
- a) almost none
- b) about 15%
- c) about 30%
- d) I don't know

---

*After the lab only:*

**7.** How long did the lab take you? ______ minutes

**8.** Circle one: the predict-then-run format helped me understand the results.
strongly disagree 1 2 3 4 5 strongly agree

**9.** One thing that confused you, or one thing you'd change: ________________________________

---
---

# Answer key (for the tester only; don't hand out)

| Q | Answer | Why (and where the lab shows it) |
|---|---|---|
| 1 | **b** | Power flows back toward the substation, so voltage rises toward the solar (Lab 1, Part A). |
| 2 | **b** | P ≈ V × I = 2.4 kV × 165 A ≈ 400 kW; the lab's bus 652 hosts 440 kW (Lab 1, Part C). |
| 3 | **b** | Reactive power adds current. At a thermal limit, bus 633 drops from 2,570 to 2,410 kW, −6% (Lab 2, Part B). |
| 4 | **b** | The band is 2 V but one tap is 0.75 V, so the tap depends on history. Bus 646: 1,100 kW snapshot vs 800 kW over a day (Lab 2, Part D). |
| 5 | **b** | It's full by 09:30 at every bus on the feeder (Lab 3, Part B). |
| 6 | **b** | 15.4% on the study day, the same at every bus, because it depends only on the shape of the sun curve (Lab 3, Part D). |

## How to run the test (about 45 minutes per person)
1. Hand out the quiz. Mark it "Before". 5 minutes.
2. The student does one lab (Lab 3 is the main one) on your laptop, with you watching but not helping unless they're stuck on Python. Note the time.
3. A fresh copy of the quiz, marked "After", plus questions 7-9.
4. Record each answer in `user_test/results.csv` (columns: student, phase, q1 ... q6, minutes, rating).

Report on the poster: number of students, average score before and after **on the questions for the lab(s) they did**, average time, average rating, and one or two quotes from question 9. Report the real numbers, however small; with 3-5 students, say "n = 4", not percentages alone.
