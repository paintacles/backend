"""The wording of the review thank-you email: many versions, one picked per review, so people who
review often do not read the same message every time.

Its job is to make a customer feel they chose well and that the shop is glad to have them, so that
the next order feels natural, without ever selling. Nothing here offers a discount, names another
product or praises the person. The comfort comes from true things about the purchase: it was made
after they ordered it, nothing was left over or wasted, it was picked on purpose.

Two groups. Reviews averaging 3.5 stars or more get the "you chose well" versions. Anything lower
gets versions that thank the customer for being candid and point to support, because telling
someone who gave one star that they chose well would be tone deaf.

Placeholders: {name}, {product}, {order}, {was} ("was" or "were").
"""

import hashlib
from dataclasses import dataclass
from typing import Literal

Tone = Literal["positive", "critical"]


@dataclass(frozen=True)
class Copy:
    subject: str
    lines: tuple[str, ...]
    tone: Tone


VERSIONS: tuple[Copy, ...] = (
    Copy(
        "Thank you for your review of {product}",
        (
            "Hi {name}, thank you for taking the time to review {product}.",
            "{product} {was} printed after you ordered, made for you rather than taken off a shelf. That is a good way to get something, and we are glad you chose it here.",
            "Your review will appear once a person has checked it.",
        ),
        "positive",
    ),
    Copy(
        "Thank you, {name}",
        (
            "Hi {name}, your review of {product} is in, and we are grateful for it.",
            "Nothing in this shop is made until somebody chooses it. {product} exists because you did, and it was a good choice.",
            "It shows on the product page after a quick check.",
        ),
        "positive",
    ),
    Copy(
        "Thank you for being our customer",
        (
            "Hi {name}, thank you for reviewing {product}, and for being our customer.",
            "Ordering something made just for you takes a little trust, because you cannot hold it first. It was a sound choice, and we are happy to have earned that trust.",
            "Your review will be public after a quick check.",
        ),
        "positive",
    ),
    Copy(
        "Your review of {product}",
        (
            "Hi {name}, we have your review of {product}.",
            "You looked at the design, picked a size and a colour, and decided. That is how a good purchase is made, and it is a pleasure to be the place you made it.",
            "A person checks each review before it goes up, so yours will appear shortly.",
        ),
        "positive",
    ),
    Copy(
        "A note of thanks for order {order}",
        (
            "Hi {name}, thank you for the review that came with order {order}.",
            "Because {product} {was} printed to order, nothing was left over and nothing was wasted making it. That is a small thing, and it is part of why choosing this way is worth feeling good about.",
            "Once it has been checked, your review will show with your first name and last initial.",
        ),
        "positive",
    ),
    Copy(
        "Thank you for the review",
        (
            "Hi {name}, thank you for writing about {product}.",
            "You chose something made for you and not for a crowd. We think that was a good choice, and your words will help the next person decide.",
            "It will appear after a quick check.",
        ),
        "positive",
    ),
    Copy(
        "Review received, thank you",
        (
            "Hi {name}, your review of {product} has reached us. Thank you.",
            "There is a lot of choice out there, and you picked a piece that is printed to order. That was a good choice, and customers like you are the reason we make things that way.",
            "You will see it on the product page once it has been checked.",
        ),
        "positive",
    ),
    Copy(
        "Thank you, {name}",
        (
            "Hi {name}, thank you for reviewing {product}.",
            "It is lovely to think of {product} out in the world with you. A piece made after you order it feels different from one that sat in a box for months, and we hope that shows. You made a good choice.",
            "Your review goes up after a quick check.",
        ),
        "positive",
    ),
    Copy(
        "Glad {product} found you",
        (
            "Hi {name}, thank you for the review of {product}.",
            "We are glad it found its way to you. Choosing a made to order piece was a good call, and the care that goes into printing it is the point of doing it this way.",
            "It will be visible after a quick check.",
        ),
        "positive",
    ),
    Copy(
        "Your review of {product} is saved",
        (
            "Hi {name}, your review is saved. Thank you for taking the time.",
            "Each order here is a decision somebody made on purpose, with a design and a size in mind. Yours was a good one, and we are happy to be part of it.",
            "It appears on the product page after a quick check, and you can see its status in your account.",
        ),
        "positive",
    ),
    Copy(
        "Thank you from all of us",
        (
            "Hi {name}, thank you for your review of {product}.",
            "Customers who take the time to write about what they ordered are what make a shop like this worth running. You chose well, and we are glad you let us know how it went.",
            "A person checks every review before it shows, so it may take a short while.",
        ),
        "positive",
    ),
    Copy(
        "Order {order}: thank you",
        (
            "Hi {name}, thank you for reviewing {product} from order {order}.",
            "Waiting for something to be made takes patience, and you had it. We hope the result felt worth the wait, because choosing it was a good decision.",
            "Your review will go up after a quick check.",
        ),
        "positive",
    ),
    Copy(
        "We received your review of {product}",
        (
            "Hi {name}, thank you for telling us honestly how {product} turned out.",
            "We would rather hear it than not. A review that is not all positive is kept and shown like any other, after the same check.",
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
    Copy(
        "Thank you for being straight with us",
        (
            "Hi {name}, thank you for the honest review of {product}.",
            "Being a customer here should mean that when something falls short, you can say so and be heard. A person will read yours.",
            "If you want us to look into order {order}, contact support.",
        ),
        "critical",
    ),
    Copy(
        "Your feedback on {product}",
        (
            "Hi {name}, we have your feedback on {product}.",
            "We want every order to have been worth it, and a review like this shows us where one was not.",
            "Contact support about order {order} if there is anything we can put right.",
        ),
        "critical",
    ),
    Copy(
        "Review received",
        (
            "Hi {name}, your review of {product} is saved.",
            "Thank you for taking the time even though it did not go the way you hoped. A candid review helps the next person too.",
            "It will be shown after the usual check, and support can help with order {order}.",
        ),
        "critical",
    ),
    Copy(
        "Thank you, {name}",
        (
            "Hi {name}, thank you for your review of {product}.",
            "You trusted us with an order, and saying plainly that it fell short is part of how that trust is kept. It is shown as you wrote it, after a check for things like links.",
            "If we can put anything right on order {order}, contact support.",
        ),
        "critical",
    ),
    Copy(
        "Your review of {product} is with us",
        (
            "Hi {name}, your review of {product} is with us.",
            "A person checks every review, and critical ones are kept, not removed. Your experience counts as much as anyone's.",
            "If there is a problem with order {order}, support can help.",
        ),
        "critical",
    ),
    Copy(
        "About your review of {product}",
        (
            "Hi {name}, thank you for reviewing {product}.",
            "A made to order item should be right when it arrives. If it was not, we want to know, and a review is one way to tell us.",
            "You can also contact support and we will look at order {order}.",
        ),
        "critical",
    ),
    Copy(
        "Your review is in",
        (
            "Hi {name}, your review of {product} is in.",
            "We appreciate you being a customer, and we appreciate you being candid. Both matter to us.",
            "If there is a problem with order {order}, support can help.",
        ),
        "critical",
    ),
)


def tone_for(ratings: list[int]) -> Tone:
    """ "positive" from 3.5 stars on average (a bulk review of mixed products can land between)."""
    return "positive" if sum(ratings) / len(ratings) >= 3.5 else "critical"


def pool(tone: Tone) -> list[Copy]:
    return [v for v in VERSIONS if v.tone == tone]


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
    }
    return chosen.subject.format(**values), [line.format(**values) for line in chosen.lines]
