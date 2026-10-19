"""The wording of the review thank-you email: several versions, one picked per review, so people who
review often do not read the same message every time.

Every version states something true about how this shop works (made to order, a person checks each
review, the name shown, the one edit, what happens on account deletion). None offers a discount,
recommends a product or praises the customer. A rating of 4 or 5 and a rating of 3 or lower each
have extra versions of their own, so a critical review is never told "glad it worked out".

Placeholders: {name}, {product}, {order}, {was} ("was" or "were"), {edit_days}.
"""

import hashlib
from dataclasses import dataclass
from typing import Literal

Tone = Literal["any", "positive", "critical"]


@dataclass(frozen=True)
class Copy:
    subject: str
    lines: tuple[str, ...]
    tone: Tone = "any"


VERSIONS: tuple[Copy, ...] = (
    Copy(
        "Thank you for reviewing {product}",
        (
            "Hi {name}, your review of {product} reached us.",
            "A person on our team reads each review before it goes on the product page, so it may take a short while to appear.",
            "Everything here is made to order: {product} {was} printed after you placed order {order}.",
        ),
    ),
    Copy(
        "We received your review",
        (
            "Hi {name}, thank you for writing about {product} from order {order}.",
            "Reviews in this shop come only from people whose order was delivered, and yours is now waiting for a check.",
            "Once it is approved it shows your first name and the first letter of your last name, nothing more.",
        ),
    ),
    Copy(
        "Your review of {product}",
        (
            "Hi {name}, we have your review of {product}.",
            "Because every item is printed only after it is ordered, what buyers write is the main way anyone can judge a size or a design beforehand.",
            "Yours will be added once it has been checked.",
        ),
    ),
    Copy(
        "Review received for order {order}",
        (
            "Hi {name}, your review for order {order} is saved.",
            "If you spot a typo or want to change the stars, you can edit it once, within {edit_days} days of writing it.",
            "After that, contact support and we will help.",
        ),
    ),
    Copy(
        "Thanks for the feedback on {product}",
        (
            "Hi {name}, thank you for the feedback on {product}.",
            "A person checks every review before it shows, and the shop may add a public reply beneath yours.",
            "There is nothing else you need to do.",
        ),
    ),
    Copy(
        "Thank you, {name}",
        (
            "Hi {name}, thank you for the time you spent on your review of {product}.",
            "Writing it helps the next person choose between sizes without having to guess.",
            "It will appear on the product page after a quick check.",
        ),
    ),
    Copy(
        "Your review is waiting for its check",
        (
            "Hi {name}, your review of {product} is waiting for its check.",
            "We look for links, contact details and wording that does not belong in a review. A review about the product and your experience of it is exactly what the page is for.",
            "You do not need to do anything else.",
        ),
    ),
    Copy(
        "About your review of {product}",
        (
            "Hi {name}, a short note to say your review of {product} arrived.",
            "{product} {was} made for you after order {order} was placed. Nobody can try a made to order item in a shop first, which is why reviews of them matter.",
            "Yours will be visible once it is checked.",
        ),
    ),
    Copy(
        "Your review is saved",
        (
            "Hi {name}, your review is saved.",
            "It shows as pending in your account until a person has checked it, and you can see its status there at any time.",
            "Thank you for taking the time.",
        ),
    ),
    Copy(
        "Thank you for reviewing {product}",
        (
            "Hi {name}, thank you for reviewing {product}.",
            "When it is approved it appears under your first name and last initial.",
            "If you ever delete your account, the review stays and your name is replaced with Verified buyer.",
        ),
    ),
    Copy(
        "Received: your review of {product}",
        (
            "Hi {name}, we received your review of {product}.",
            "The shop can add a public reply under a review. If we write one, it appears beneath yours.",
            "Thank you for taking the time.",
        ),
    ),
    Copy(
        "Your review was submitted",
        (
            "Hi {name}, your review of {product} was submitted.",
            "Only customers whose order was delivered can write one, which is why other buyers can rely on them.",
            "We will show it after a quick check.",
        ),
    ),
    Copy(
        "Glad to hear how {product} turned out",
        (
            "Hi {name}, thank you for your review of {product}.",
            "It is good to know the print and the delivery went the way they should.",
            "It will appear on the product page after a quick check.",
        ),
        "positive",
    ),
    Copy(
        "Thank you for the detail on {product}",
        (
            "Hi {name}, thank you for your review of {product}.",
            "Reviews that say what the item is like to use, wear or hang are the ones other buyers read most closely.",
            "It will be public once a person has checked it.",
        ),
        "positive",
    ),
    Copy(
        "Your review of {product} is in",
        (
            "Hi {name}, your review of {product} is in.",
            "A good result with a made to order item is worth recording, because the next buyer cannot see it before ordering.",
            "It appears after a quick check.",
        ),
        "positive",
    ),
    Copy(
        "We received your review of {product}",
        (
            "Hi {name}, thank you for telling us honestly how {product} turned out.",
            "A review that is not all positive is kept and shown like any other, after the same check for things like links.",
            "If something was wrong with the item or its delivery, contact support and we will look into order {order}.",
        ),
        "critical",
    ),
    Copy(
        "Your review of {product}",
        (
            "Hi {name}, your review of {product} is saved.",
            "A low rating does not stop a review from being shown. It goes through the same check as every other.",
            "If the problem is with the item or the delivery, support can look at order {order}.",
        ),
        "critical",
    ),
    Copy(
        "Thank you for the honest review",
        (
            "Hi {name}, thank you for the honest review of {product}.",
            "A person checks it like every review, and it is not removed for being critical.",
            "If you would like us to look at order {order}, contact support.",
        ),
        "critical",
    ),
)


def tone_for(ratings: list[int]) -> Tone:
    """The extra versions that fit: 4 or more on average reads as positive, 3 or less as critical."""
    average = sum(ratings) / len(ratings)
    if average >= 4:
        return "positive"
    if average <= 3:
        return "critical"
    return "any"


def pool(tone: Tone) -> list[Copy]:
    return [v for v in VERSIONS if v.tone in ("any", tone)]


def _names(titles: list[str]) -> str:
    if len(titles) == 1:
        return titles[0]
    if len(titles) == 2:
        return f"{titles[0]} and {titles[1]}"
    return f"{titles[0]}, {titles[1]} and {len(titles) - 2} more"


def compose(
    *,
    seed: str,
    name: str,
    titles: list[str],
    order_number: str,
    ratings: list[int],
    edit_days: int,
) -> tuple[str, list[str]]:
    """(subject, paragraphs) for one thank-you. `seed` (the review's id) fixes the pick, so a
    retried send is the same email while different reviews get different ones."""
    versions = pool(tone_for(ratings))
    index = int.from_bytes(hashlib.sha256(seed.encode()).digest()[:8], "big") % len(versions)
    chosen = versions[index]
    values = {
        "name": name,
        "product": _names(titles),
        "order": order_number,
        "was": "was" if len(titles) == 1 else "were",
        "edit_days": edit_days,
    }
    return chosen.subject.format(**values), [line.format(**values) for line in chosen.lines]
