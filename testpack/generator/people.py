"""Seeded, fictional identities with explicit linkage and spelling variants."""

import random
import string
from dataclasses import dataclass


def letters(rng, n):
    return "".join(rng.choices(string.ascii_uppercase, k=n))


def digits(rng, n):
    return "".join(rng.choices(string.digits, k=n))


def payment_number(rng):
    # Synthetic test range, final digit selected by the Luhn sum.
    prefix = "999998" + digits(rng, 9)
    total = sum(
        (2 * int(n) - (9 if int(n) > 4 else 0)) if i % 2 == 0 else int(n)
        for i, n in enumerate(prefix)
    )
    return prefix + str(-total % 10)


def iban(rng):
    tail = "TEST" + digits(rng, 14)
    check = 98 - int("29142829" + tail[4:] + "161100") % 97
    return f"GB{check:02d}" + tail


@dataclass(frozen=True)
class Person:
    id: int
    group: str
    first: str
    last: str
    login: str
    email: str
    staff: str
    phone: str
    dob: str
    home: str
    salary: str
    gov: str
    bank: str

    @property
    def name(self):
        return self.first + " " + self.last

    def variant(self, n):
        if n % 6 == 0:
            return self.first[0] + ". " + self.last
        if n % 6 == 1:
            return "Dr. " + self.name
        if n % 6 == 2:
            return self.name.upper()
        if n % 6 == 3 and self.group == "Arabic":
            return (
                "Yusuf " + self.last
                if self.first == "Yousef"
                else self.first.replace("aa", "a") + " " + self.last
            )
        if n % 6 == 4:
            return self.first + "\n" + self.last
        return self.name


def roster(seed, eng, domain):
    pools = [
        (
            "Indian",
            ["Anika", "Nikhil", "Kiran", "Diya", "Vijay", "Asha"],
            ["Menon", "Rao", "Joshi", "Patel", "Kumar", "Basu"],
        ),
        (
            "Arabic",
            ["Yousef", "Maaha", "Saara", "Haadi", "Naadia", "Aamir"],
            ["Haddad", "Aziz", "Khalil", "Malik", "Nasser", "Amin"],
        ),
        (
            "Western",
            ["Jenkins", "Rose", "May", "Taylor", "Robin", "Grace"],
            ["Brooks", "Miller", "Day", "Walker", "Bell", "Baker"],
        ),
    ]
    result = []
    for i in range(18):
        # One shared person is intentional. Other identities are scoped to the engagement.
        source = "shared" if i == 0 and eng in {"eng-t01", "eng-t02"} else eng
        r = random.Random(f"{seed}:{source}:{i}")
        group, names, surnames = pools[i % 3]
        first = names[i // 3]
        last = (
            r.choice(surnames)
            + r.choice(["an", "il", "or", "en", "i", "on"])
            + letters(r, 2).lower()
        )
        login = "u" + letters(r, 7).lower()
        email = login + "@" + (domain if i % 4 != 3 else "contractor.invalid")
        result.append(
            Person(
                i + 1,
                group,
                first,
                last,
                login,
                email,
                "EMP-" + digits(r, 7),
                "+91" + r.choice("6789") + digits(r, 9),
                f"198{i % 10}-{i % 12 + 1:02d}-{r.randint(1, 28):02d}",
                f"{r.randint(10, 999)} {letters(r, 5)} Lane",
                str(r.randint(100000, 999999)),
                letters(r, 5) + digits(r, 4) + letters(r, 1),
                iban(r),
            )
        )
    return result
