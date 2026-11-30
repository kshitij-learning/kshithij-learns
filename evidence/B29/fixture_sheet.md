# Fixture: Functions, domain of a function (B29)

Version `fixture-functions-domain-v1` · checked by: checked by the project owner

## Misconceptions

### FIX.MIS.FUNC_DOMAIN.01 (High)

- **Wrong belief:** For $\log_b t$ with $0 < b < 1$, the inequality $\log_b t \ge 0$ gives $t \ge 1$, as it would for $b > 1$.

- **Correct idea:** When $0 < b < 1$, $\log_b t$ is decreasing, so $\log_b t \ge 0$ means $0 < t \le 1$.

- **Why it is held:** Almost every log inequality you have solved used base $10$, $e$ or $2$, where the direction of the inequality stays the same.

- **To the student:** You treated a log with base less than 1 like a log with base greater than 1. With a base less than 1, $\log_b t$ goes down as $t$ goes up, so the inequality flips.

- **Fix:** Before removing a log, check its base. If the base lies between 0 and 1, reverse the inequality, and keep the argument positive.

### FIX.MIS.FUNC_DOMAIN.02 (High)

- **Wrong belief:** A square root in a denominator only needs a non-negative radicand.

- **Correct idea:** $\frac{1}{\sqrt{g(x)}}$ needs $g(x) > 0$: the root must exist and must not be zero.

- **Why it is held:** For $\sqrt{g(x)}$ on its own, $g(x) \ge 0$ is exactly right, so it is natural to reuse it.

- **To the student:** You allowed the expression under the root to be zero, but the root sits in a denominator, and division by zero is not allowed.

- **Fix:** List every operation and its condition: a square root needs $\ge 0$ and a denominator needs $\ne 0$. Together they give $> 0$.

### FIX.MIS.FUNC_DOMAIN.03 (Very High)

- **Wrong belief:** For a nested function, one of its conditions is enough to fix the domain.

- **Correct idea:** Every layer restricts the domain. For $\sqrt{\log_b g(x)}$ you need $g(x) > 0$ for the log and $\log_b g(x) \ge 0$ for the root, and the domain is where both hold.

- **Why it is held:** One condition is usually the visible one, and the other often looks as if it holds automatically.

- **To the student:** You kept only one of the conditions. The log needs a positive argument and the square root needs a non-negative value, and the domain must satisfy both.

- **Fix:** Work from the inside out: write one condition for each operation, then intersect them.

### FIX.MIS.FUNC_DOMAIN.04 (Medium)

- **Wrong belief:** Cancelling a common factor does not change the domain.

- **Correct idea:** The domain is set by the function as written: $\frac{(x - a)\,h(x)}{x - a}$ is undefined at $x = a$ even though it simplifies to $h(x)$.

- **Why it is held:** Simplifying first is usually the right move when evaluating, so it feels safe when finding a domain too.

- **To the student:** You simplified before finding the domain. The original function divides by zero at that point, so the point stays out of the domain even after cancelling.

- **Fix:** Find the domain from the original expression before simplifying anything.

## Probes

- **P1** (FIX.MIS.FUNC_DOMAIN.01): If $\log_{0.5} t \ge 0$, which is true? **A** $t \ge 1$ · **B** $0 < t \le 1$ · **C** $t \le 0$ · **D** $t > 0.5$ → **B**

- **P2** (FIX.MIS.FUNC_DOMAIN.02): For which $x$ is $\frac{1}{\sqrt{x}}$ defined? **A** $x \ge 0$ · **B** $x > 0$ · **C** $x \ne 0$ · **D** All real $x$ → **B**

- **P3** (FIX.MIS.FUNC_DOMAIN.03): What is the domain of $\sqrt{\log_2 x}$? **A** $x > 0$ · **B** $x \ge 1$ · **C** $x \ge 0$ · **D** $x > 1$ → **B**

- **P4** (FIX.MIS.FUNC_DOMAIN.04): Is $f(x) = \frac{x^2 - 4}{x - 2}$ defined at $x = 2$? **A** Yes, $f(2) = 4$ · **B** No · **C** Yes, $f(2) = 0$ · **D** Yes, because it simplifies to $x + 2$ → **B**

## Questions and cards

### FIX_Q01 (MCQ, key A)

What is the domain of $f(x) = \sqrt{\log_{0.5}(x - 1)}$?

- **A** $(1, 2]$ ✓

- **B** $[2, \infty)$

- **C** $(1, \infty)$

- **D** $[1, 2]$

Solution: The log needs $x - 1 > 0$, so $x > 1$. The square root needs $\log_{0.5}(x - 1) \ge 0$. The base $0.5$ is less than 1, so this means $0 < x - 1 \le 1$. Both hold for $1 < x \le 2$, so the domain is $(1, 2]$.

- **Card for B** (misconception): You solved $\log_{0.5}(x - 1) \ge 0$ as $x - 1 \ge 1$, which gives $x \ge 2$. → FIX.MIS.FUNC_DOMAIN.01, probe 1

- **Card for C** (misconception): You used only $x - 1 > 0$, the condition for the log, and dropped $\log_{0.5}(x - 1) \ge 0$, the condition for the square root. → FIX.MIS.FUNC_DOMAIN.03, probe 3

- **Card for D** (execution_slip): You solved the inequality correctly but included $x = 1$, where $\log_{0.5}(x - 1) = \log_{0.5} 0$ is undefined. Fix: The log needs $x - 1 > 0$, so $x = 1$ is excluded: the domain is $(1, 2]$.

### FIX_Q02 (MCQ, key A)

What is the domain of $f(x) = \frac{1}{\sqrt{4 - x^2}}$?

- **A** $(-2, 2)$ ✓

- **B** $[-2, 2]$

- **C** $(-\infty, -2) \cup (2, \infty)$

- **D** $\mathbb{R} \setminus \{-2, 2\}$

Solution: The square root needs $4 - x^2 \ge 0$ and the denominator needs $\sqrt{4 - x^2} \ne 0$, so $4 - x^2 > 0$. $x^2 < 4$ gives $-2 < x < 2$. The domain is $(-2, 2)$.

- **Card for B** (misconception): You solved $4 - x^2 \ge 0$, which allows $x = \pm 2$, where the denominator is $\sqrt{0} = 0$. → FIX.MIS.FUNC_DOMAIN.02, probe 2

- **Card for C** (execution_slip): You solved $x^2 < 4$ but took the outside of the roots, which is where $x^2 > 4$. Fix: $x^2 < 4$ holds between the roots: $-2 < x < 2$.

- **Card for D** (concept_fallback): unmapped_option; top misconceptions FIX.MIS.FUNC_DOMAIN.02, FIX.MIS.FUNC_DOMAIN.03

### FIX_Q03 (MCQ, key A)

What is the domain of $f(x) = \sqrt{\log_{1/3}(2x - 3)}$?

- **A** $\left(\frac{3}{2}, 2\right]$ ✓

- **B** $[2, \infty)$

- **C** $\left(\frac{3}{2}, \infty\right)$

- **D** $\left(\frac{3}{2}, 2\right)$

Solution: The log needs $2x - 3 > 0$, so $x > \frac{3}{2}$. The square root needs $\log_{1/3}(2x - 3) \ge 0$. The base $\frac{1}{3}$ is less than 1, so this means $0 < 2x - 3 \le 1$, which gives $x \le 2$. The domain is $\left(\frac{3}{2}, 2\right]$.

- **Card for B** (misconception): You solved $\log_{1/3}(2x - 3) \ge 0$ as $2x - 3 \ge 1$, which gives $x \ge 2$. → FIX.MIS.FUNC_DOMAIN.01, probe 1

- **Card for C** (misconception): You used only $2x - 3 > 0$, the condition for the log, and dropped $\log_{1/3}(2x - 3) \ge 0$, the condition for the square root. → FIX.MIS.FUNC_DOMAIN.03, probe 3

- **Card for D** (execution_slip): You solved $\log_{1/3}(2x - 3) > 0$ instead of $\ge 0$, which drops $x = 2$. Fix: At $x = 2$, $\log_{1/3} 1 = 0$ and $\sqrt{0} = 0$ is defined, so $x = 2$ belongs: the domain is $\left(\frac{3}{2}, 2\right]$.

### FIX_Q04 (MCQ, key A)

What is the domain of $f(x) = \frac{x^2 - 1}{x - 1}$?

- **A** $\mathbb{R} \setminus \{1\}$ ✓

- **B** $\mathbb{R}$

- **C** $\mathbb{R} \setminus \{-1\}$

- **D** $(1, \infty)$

Solution: The function is undefined where its denominator is zero: $x - 1 = 0$ at $x = 1$. Cancelling $x - 1$ does not change this: the original expression is undefined at $x = 1$. The domain is $\mathbb{R} \setminus \{1\}$.

- **Card for B** (misconception): You cancelled $x - 1$ to get $f(x) = x + 1$, then found the domain of $x + 1$. → FIX.MIS.FUNC_DOMAIN.04, probe 4

- **Card for C** (execution_slip): You solved $x - 1 = 0$ as $x = -1$. Fix: $x - 1 = 0$ gives $x = 1$, so the domain is $\mathbb{R} \setminus \{1\}$.

- **Card for D** (concept_fallback): unmapped_option; top misconceptions FIX.MIS.FUNC_DOMAIN.04

### FIX_Q05 (MCQ, key A)

What is the domain of $f(x) = \log_2(x^2 - 5x + 6)$?

- **A** $(-\infty, 2) \cup (3, \infty)$ ✓

- **B** $(2, 3)$

- **C** $(-\infty, 2] \cup [3, \infty)$

- **D** $\mathbb{R}$

Solution: The log needs $x^2 - 5x + 6 > 0$. Factorise: $(x - 2)(x - 3) > 0$, which holds for $x < 2$ or $x > 3$. The domain is $(-\infty, 2) \cup (3, \infty)$.

- **Card for B** (execution_slip): You solved $(x - 2)(x - 3) > 0$ but took the interval between the roots, where the product is negative. Fix: A product of two factors is positive outside its roots: $x < 2$ or $x > 3$.

- **Card for C** (execution_slip): You included $x = 2$ and $x = 3$, where $x^2 - 5x + 6 = 0$ and $\log_2 0$ is undefined. Fix: The log needs its argument strictly positive, so the roots are excluded.

- **Card for D** (concept_fallback): unmapped_option; top misconceptions FIX.MIS.FUNC_DOMAIN.03

### FIX_Q06 (MCQ, key A)

What is the domain of $f(x) = \frac{1}{\sqrt{x - 3}}$?

- **A** $(3, \infty)$ ✓

- **B** $[3, \infty)$

- **C** $(-\infty, 3)$

- **D** $\mathbb{R} \setminus \{3\}$

Solution: The square root needs $x - 3 \ge 0$ and the denominator needs $\sqrt{x - 3} \ne 0$, so $x - 3 > 0$. The domain is $(3, \infty)$.

- **Card for B** (misconception): You solved $x - 3 \ge 0$, which allows $x = 3$, where the denominator is $\sqrt{0} = 0$. → FIX.MIS.FUNC_DOMAIN.02, probe 2

- **Card for C** (execution_slip): You solved $x - 3 > 0$ as $x < 3$. Fix: $x - 3 > 0$ gives $x > 3$, so the domain is $(3, \infty)$.

- **Card for D** (concept_fallback): unmapped_option; top misconceptions FIX.MIS.FUNC_DOMAIN.02, FIX.MIS.FUNC_DOMAIN.03

### FIX_Q07 (MCQ, key A)

What is the domain of $f(x) = \sqrt{\log_{0.1}(x + 2)}$?

- **A** $(-2, -1]$ ✓

- **B** $[-1, \infty)$

- **C** $(-2, \infty)$

- **D** $[-2, -1]$

Solution: The log needs $x + 2 > 0$, so $x > -2$. The square root needs $\log_{0.1}(x + 2) \ge 0$. The base $0.1$ is less than 1, so this means $0 < x + 2 \le 1$, which gives $x \le -1$. The domain is $(-2, -1]$.

- **Card for B** (misconception): You solved $\log_{0.1}(x + 2) \ge 0$ as $x + 2 \ge 1$, which gives $x \ge -1$. → FIX.MIS.FUNC_DOMAIN.01, probe 1

- **Card for C** (misconception): You used only $x + 2 > 0$, the condition for the log, and dropped $\log_{0.1}(x + 2) \ge 0$, the condition for the square root. → FIX.MIS.FUNC_DOMAIN.03, probe 3

- **Card for D** (execution_slip): You included $x = -2$, where $\log_{0.1}(x + 2) = \log_{0.1} 0$ is undefined. Fix: The log needs $x + 2 > 0$, so $x = -2$ is excluded: the domain is $(-2, -1]$.

### FIX_Q08 (MCQ, key A)

What is the domain of $f(x) = \frac{x^2 - 9}{x + 3}$?

- **A** $\mathbb{R} \setminus \{-3\}$ ✓

- **B** $\mathbb{R}$

- **C** $\mathbb{R} \setminus \{3\}$

- **D** $\mathbb{R} \setminus \{-3, 3\}$

Solution: The denominator is zero at $x = -3$. Cancelling $x + 3$ does not change this: the original expression is undefined at $x = -3$. The domain is $\mathbb{R} \setminus \{-3\}$.

- **Card for B** (misconception): You cancelled $x + 3$ to get $f(x) = x - 3$, then found the domain of $x - 3$. → FIX.MIS.FUNC_DOMAIN.04, probe 4

- **Card for C** (execution_slip): You solved $x + 3 = 0$ as $x = 3$. Fix: $x + 3 = 0$ gives $x = -3$, so the domain is $\mathbb{R} \setminus \{-3\}$.

- **Card for D** (concept_fallback): unmapped_option; top misconceptions FIX.MIS.FUNC_DOMAIN.04

### FIX_Q09 (numeric, key 5)

How many integers are in the domain of $f(x) = \sqrt{\log_{1/2}\left(\frac{x - 1}{5}\right)}$?

Solution: The log needs $\frac{x - 1}{5} > 0$, so $x > 1$. The square root needs $\log_{1/2}\left(\frac{x - 1}{5}\right) \ge 0$. The base $\frac{1}{2}$ is less than 1, so this means $0 < \frac{x - 1}{5} \le 1$, which gives $x \le 6$. The domain is $(1, 6]$, which holds the integers $2, 3, 4, 5, 6$: five of them.

- **Card for a wrong numeric answer** (concept_fallback): numeric; top misconceptions FIX.MIS.FUNC_DOMAIN.01, FIX.MIS.FUNC_DOMAIN.03

### FIX_Q10 (numeric, key 6)

How many integers are in the domain of $f(x) = \frac{\sqrt{9 - x^2}}{x - 1}$?

Solution: The square root needs $9 - x^2 \ge 0$, so $-3 \le x \le 3$. The denominator needs $x - 1 \ne 0$, so $x \ne 1$. The integers $-3, -2, -1, 0, 2, 3$ remain: six of them.

- **Card for a wrong numeric answer** (concept_fallback): numeric; top misconceptions FIX.MIS.FUNC_DOMAIN.03
