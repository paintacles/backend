"""Review errors. Each maps to one stable code in the routers."""

from uuid import UUID


class ReviewTargetNotFoundError(Exception):
    """Nothing the customer is allowed to review matches: not bought, not delivered, or not
    theirs. One answer for all three, so the route cannot be used to probe other people's orders."""

    def __init__(self, ref: object = None) -> None:
        super().__init__("There is nothing to review here")
        self.ref = ref


class ReviewWindowClosedError(Exception):
    def __init__(self) -> None:
        super().__init__("The time to review this product has passed")


class ReviewOrderNotEligibleError(Exception):
    def __init__(self) -> None:
        super().__init__("Orders that were cancelled or refunded cannot be reviewed")


class ReviewExistsError(Exception):
    def __init__(self) -> None:
        super().__init__("You have already reviewed this product")


class ReviewNotFoundError(Exception):
    def __init__(self, review_id: UUID) -> None:
        super().__init__(f"review not found: {review_id}")
        self.review_id = review_id


class ReviewEditUsedError(Exception):
    def __init__(self) -> None:
        super().__init__("A review can be edited once. Contact support to change it again")


class ReviewEditWindowClosedError(Exception):
    def __init__(self) -> None:
        super().__init__("The time to edit this review has passed. Contact support to change it")


class ReviewNotEditableError(Exception):
    def __init__(self) -> None:
        super().__init__("This review cannot be edited. Contact support")


class InvalidReviewTransitionError(Exception):
    def __init__(self, current: str, wanted: str) -> None:
        super().__init__(f"a {current} review cannot become {wanted}")
        self.current = current
        self.wanted = wanted


class InjectionRefusedError(Exception):
    """An admin tried to record a review the order does not support."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason
