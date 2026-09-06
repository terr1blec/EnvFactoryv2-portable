import re
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ENVIRONMENT_CLOCK = "2026-08-15T14:00:00.000Z"
STRIPE_BASE_UNIX = 1786802400
STRIPE_EXPIRY_SECONDS = 86400

_STRIPE_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _stripe_suffix(counter: int, length: int) -> str:
    """Deterministically encode a counter into a fixed-length alphanumeric suffix."""
    chars = []
    n = counter
    for _ in range(length):
        chars.append(_STRIPE_ALPHABET[n % len(_STRIPE_ALPHABET)])
        n //= len(_STRIPE_ALPHABET)
    return "".join(chars)


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class User(BaseModel):
    """A Thinkific learner profile."""

    id: int = Field(..., ge=0, description="Thinkific user id")
    first_name: str = Field(..., description="Given name of the learner")
    last_name: str = Field(..., description="Surname of the learner")
    email: str = Field(..., description="Unique email address")
    phone_number: Optional[str] = Field(default=None, description="Optional contact number")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    updated_at: str = Field(..., description="ISO-8601 update timestamp")


class Product(BaseModel):
    """The purchasable self-paced CE course."""

    id: int = Field(..., ge=0, description="Thinkific product id")
    name: str = Field(..., description="Course name")
    subtitle: str = Field(..., description="Short course subtitle")
    description: str = Field(..., description="Catalog blurb")
    product_type: str = Field(default="course", description="Fixed enum value")
    price: str = Field(..., description="Displayed price as a string")
    keywords: str = Field(..., description="Comma-separated catalog keywords")
    published: bool = Field(default=True, description="Whether the product is published")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    updated_at: str = Field(..., description="ISO-8601 update timestamp")


class Chapter(BaseModel):
    """A curriculum module inside the product."""

    id: int = Field(..., ge=0, description="Thinkific chapter id")
    name: str = Field(..., description="Module title")
    position: int = Field(..., ge=1, description="Order within the product")
    product_id: int = Field(..., ge=0, description="Owning product id")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    updated_at: str = Field(..., description="ISO-8601 update timestamp")


class Content(BaseModel):
    """A single video lesson inside a chapter."""

    id: int = Field(..., ge=0, description="Thinkific content id")
    name: str = Field(..., description="Lesson title")
    position: int = Field(..., ge=1, description="Order within its chapter")
    contentable_type: str = Field(default="Video", description="Enum value for the media type")
    contentable_id: int = Field(..., ge=0, description="Id of the underlying media object")
    chapter_id: int = Field(..., ge=0, description="Owning chapter id")
    duration_minutes: int = Field(..., ge=0, description="Duration in minutes")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    updated_at: str = Field(..., description="ISO-8601 update timestamp")


class Enrollment(BaseModel):
    """Grant of course access after a paid checkout."""

    id: int = Field(..., ge=0, description="Thinkific enrollment id")
    user_id: int = Field(..., ge=0, description="Learner id")
    product_id: int = Field(..., ge=0, description="Course id")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    updated_at: str = Field(..., description="ISO-8601 update timestamp")
    activated_at: str = Field(..., description="ISO-8601 timestamp set on creation")
    expired_at: Optional[str] = Field(default=None, description="Nullable expiry timestamp")
    is_active: bool = Field(default=True, description="True until delete_enrollment")
    is_expired: bool = Field(default=False, description="Always false for this course")


class Completion(BaseModel):
    """Record that a learner finished one video lesson."""

    id: int = Field(..., ge=0, description="Thinkific completion id")
    user_id: int = Field(..., ge=0, description="Learner id")
    content_id: int = Field(..., ge=0, description="Completed lesson id")
    created_at: str = Field(..., description="ISO-8601 completion timestamp")
    updated_at: str = Field(..., description="ISO-8601 update timestamp")


class CheckoutSession(BaseModel):
    """Stripe one-time payment transaction."""

    id: str = Field(..., description="Stripe checkout session id")
    object: str = Field(default="checkout_session", description="Stripe object type")
    mode: str = Field(default="payment", description="Fixed mode for one-time purchase")
    status: str = Field(..., description="open | complete | expired")
    payment_status: str = Field(..., description="unpaid | paid | no_payment_required")
    url: str = Field(..., description="Simulated hosted checkout URL")
    client_reference_id: str = Field(..., description="Thinkific user id as a string")
    customer_email: str = Field(..., description="Buyer email")
    amount_total: int = Field(default=14900, ge=0, description="Charge amount in cents")
    currency: str = Field(default="usd", description="Currency code")
    payment_intent: str = Field(..., description="PaymentIntent id")
    metadata: Dict[str, str] = Field(default_factory=dict, description="product_id and user_id as strings")
    success_url: str = Field(..., description="Success URL")
    cancel_url: str = Field(..., description="Cancel URL")
    created: int = Field(..., ge=0, description="Unix creation seconds")
    expires_at: int = Field(..., ge=0, description="Unix expiry seconds")


class PaymentIntent(BaseModel):
    """The underlying Stripe charge."""

    id: str = Field(..., description="Stripe PaymentIntent id")
    object: str = Field(default="payment_intent", description="Stripe object type")
    amount: int = Field(default=14900, ge=0, description="Charge amount in cents")
    currency: str = Field(default="usd", description="Currency code")
    status: str = Field(..., description="Enum of PaymentIntent statuses")
    payment_method: Optional[str] = Field(default=None, description="Stripe test token")
    receipt_email: str = Field(..., description="Buyer email for receipts")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Owning session id")
    created: int = Field(..., ge=0, description="Unix creation seconds")


class Refund(BaseModel):
    """Money returned after a completed purchase."""

    id: str = Field(..., description="Stripe Refund id")
    object: str = Field(default="refund", description="Stripe object type")
    amount: int = Field(..., ge=0, description="Refunded amount in cents")
    currency: str = Field(default="usd", description="Currency code")
    status: str = Field(default="succeeded", description="Refund status")
    payment_intent: str = Field(..., description="The refunded PaymentIntent id")
    reason: str = Field(default="requested_by_customer", description="Refund reason")
    created: int = Field(..., ge=0, description="Unix creation seconds")


class CertificateUser(BaseModel):
    """Learner identity snapshot on a certificate."""

    id: int = Field(..., ge=0, description="Learner id")
    first_name: str = Field(..., description="Given name")
    last_name: str = Field(..., description="Surname")
    email: str = Field(..., description="Email address")


class Certificate(BaseModel):
    """CE completion credential issued at 100% progress."""

    certificate_id: str = Field(..., description="Identifier in the TAI-CERT-YYYY-#### scheme")
    user_id: int = Field(..., ge=0, description="Learner id")
    product_id: int = Field(..., ge=0, description="Course id")
    product_name: str = Field(..., description="Course name")
    ce_hours: int = Field(..., ge=0, description="CE hours awarded")
    completion_percent: float = Field(..., ge=0, description="Completed percentage at issuance")
    issued_at: str = Field(..., description="ISO-8601 issuance timestamp")
    verification_url: str = Field(..., description="Stable verification URL")
    user: CertificateUser = Field(..., description="Learner identity snapshot")


def _seed_users() -> Dict[int, User]:
    return {
        31231412: User(
            id=31231412,
            first_name="Jordan",
            last_name="Avery",
            email="jordan.avery@example.com",
            phone_number=None,
            created_at=ENVIRONMENT_CLOCK,
            updated_at=ENVIRONMENT_CLOCK,
        )
    }


def _seed_products() -> Dict[int, Product]:
    created = "2026-05-01T14:30:00.000Z"
    return {
        39871234: Product(
            id=39871234,
            name="Art Therapy Basics",
            subtitle="A 12-hour foundational course in art therapy",
            description="Self-paced introductory course covering the history, theory, materials, methods, populations, and ethical practice of art therapy. Successful completion awards 12 continuing education hours.",
            product_type="course",
            price="149.00",
            keywords="art therapy, continuing education, CE, self-paced",
            published=True,
            created_at=created,
            updated_at=created,
        )
    }


def _seed_chapters() -> Dict[int, Chapter]:
    created = "2026-05-01T14:30:00.000Z"
    data = [
        (55660101, "Introduction to Art Therapy", 1),
        (55660102, "History & Theoretical Foundations", 2),
        (55660103, "Materials, Methods & Directives", 3),
        (55660104, "Populations & Settings", 4),
        (55660105, "Ethics & Professional Practice", 5),
        (55660106, "Application & Completion", 6),
    ]
    return {
        cid: Chapter(
            id=cid,
            name=name,
            position=pos,
            product_id=39871234,
            created_at=created,
            updated_at=created,
        )
        for cid, name, pos in data
    }


def _seed_contents() -> Dict[int, Content]:
    created = "2026-05-01T14:30:00.000Z"
    data = [
        (99200101, "Welcome & Course Overview", 1, 88110001, 55660101),
        (99200102, "What Is Art Therapy?", 2, 88110002, 55660101),
        (99200103, "Origins of Art Therapy", 1, 88110003, 55660102),
        (99200104, "Key Figures: Naumburg & Kramer", 2, 88110004, 55660102),
        (99200105, "Art Materials & Media", 1, 88110005, 55660103),
        (99200106, "Designing Art Directives", 2, 88110006, 55660103),
        (99200107, "Children & Adolescents", 1, 88110007, 55660104),
        (99200108, "Adults, Elders & Community Settings", 2, 88110008, 55660104),
        (99200109, "Ethics & Scope of Practice", 1, 88110009, 55660105),
        (99200110, "Documentation & Assessment", 2, 88110010, 55660105),
        (99200111, "Case Studies in Art Therapy", 1, 88110011, 55660106),
        (99200112, "Course Wrap-Up & Certificate", 2, 88110012, 55660106),
    ]
    return {
        cid: Content(
            id=cid,
            name=name,
            position=pos,
            contentable_type="Video",
            contentable_id=media_id,
            chapter_id=chapter_id,
            duration_minutes=60,
            created_at=created,
            updated_at=created,
        )
        for cid, name, pos, media_id, chapter_id in data
    }


class ArtTherapyState(BaseModel):
    """Top-level scenario model holding the full purchase-and-progress state."""

    current_time: str = Field(default=ENVIRONMENT_CLOCK, description="Fixed environment clock")
    next_user_id: int = Field(default=31231413, ge=0, description="Next auto-assigned user id")
    next_enrollment_id: int = Field(default=87654321, ge=0, description="Next auto-assigned enrollment id")
    next_completion_id: int = Field(default=55667788, ge=0, description="Next auto-assigned completion id")
    next_certificate_number: int = Field(default=1, ge=0, description="Next certificate sequence number")
    checkout_session_counter: int = Field(default=0, ge=0, description="Counter for deterministic session ids")
    payment_intent_counter: int = Field(default=0, ge=0, description="Counter for deterministic PaymentIntent ids")
    refund_counter: int = Field(default=0, ge=0, description="Counter for deterministic refund ids")
    users: Dict[int, User] = Field(default_factory=_seed_users, description="Learners keyed by user id")
    products: Dict[int, Product] = Field(default_factory=_seed_products, description="Catalog keyed by product id")
    chapters: Dict[int, Chapter] = Field(default_factory=_seed_chapters, description="Curriculum chapters keyed by id")
    contents: Dict[int, Content] = Field(default_factory=_seed_contents, description="Curriculum contents keyed by id")
    enrollments: Dict[int, Enrollment] = Field(default_factory=dict, description="Enrollments keyed by id")
    completions: Dict[int, Completion] = Field(default_factory=dict, description="Completions keyed by id")
    checkout_sessions: Dict[str, CheckoutSession] = Field(default_factory=dict, description="Checkout sessions keyed by id")
    payment_intents: Dict[str, PaymentIntent] = Field(default_factory=dict, description="PaymentIntents keyed by id")
    refunds: Dict[str, Refund] = Field(default_factory=dict, description="Refunds keyed by id")
    certificates: Dict[str, Certificate] = Field(default_factory=dict, description="Certificates keyed by certificate id")


DATABASE_SCHEMA = [
    User,
    Product,
    Chapter,
    Content,
    Enrollment,
    Completion,
    CheckoutSession,
    PaymentIntent,
    Refund,
    CertificateUser,
    Certificate,
    ArtTherapyState,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class ArtTherapyEnrollment:
    """Purchase-and-progress environment for the Art Therapy Basics CE course."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ArtTherapyState(**config)

    # ---- helpers ----------------------------------------------------------

    def _error(self, code: str, message: str, **context) -> dict:
        result = {"error": code, "message": message}
        for key, value in context.items():
            result[key] = value
        return result

    def _pagination(self, items: List[dict], limit: int, page: int) -> dict:
        if limit < 1:
            limit = 1
        if page < 1:
            page = 1
        total = len(items)
        start = (page - 1) * limit
        return {
            "items": items[start:start + limit],
            "meta": {"pagination": {"limit": limit, "page": page, "total": total}},
        }

    def _active_enrollment(self, user_id: int, product_id: int) -> Optional[Enrollment]:
        for enrollment in self.config.enrollments.values():
            if enrollment.user_id == user_id and enrollment.product_id == product_id and enrollment.is_active:
                return enrollment
        return None

    def _has_paid_session(self, user_id: int, product_id: int) -> bool:
        for session in self.config.checkout_sessions.values():
            if (
                session.client_reference_id == str(user_id)
                and session.metadata.get("product_id") == str(product_id)
                and session.status == "complete"
                and session.payment_status == "paid"
            ):
                return True
        return False

    def _product_of_content(self, content_id: int) -> int:
        content = self.config.contents[content_id]
        return self.config.chapters[content.chapter_id].product_id

    def _contents_of_product(self, product_id: int) -> List[int]:
        result = []
        for content in self.config.contents.values():
            if self.config.chapters[content.chapter_id].product_id == product_id:
                result.append(content.id)
        return result

    def _completed_count(self, user_id: int, product_id: int) -> int:
        content_ids = self._contents_of_product(product_id)
        return sum(
            1
            for completion in self.config.completions.values()
            if completion.user_id == user_id and completion.content_id in content_ids
        )

    def _completion_for(self, user_id: int, content_id: int) -> Optional[Completion]:
        for completion in self.config.completions.values():
            if completion.user_id == user_id and completion.content_id == content_id:
                return completion
        return None

    def _certificate_for(self, user_id: int, product_id: int) -> Optional[Certificate]:
        for certificate in self.config.certificates.values():
            if certificate.user_id == user_id and certificate.product_id == product_id:
                return certificate
        return None

    def _refunded_total(self, payment_intent_id: str) -> int:
        return sum(refund.amount for refund in self.config.refunds.values() if refund.payment_intent == payment_intent_id)

    def _next_session_id(self) -> str:
        counter = self.config.checkout_session_counter
        self.config.checkout_session_counter += 1
        return "cs_test_" + _stripe_suffix(counter, 28)

    def _next_payment_intent_id(self) -> str:
        counter = self.config.payment_intent_counter
        self.config.payment_intent_counter += 1
        return "pi_" + _stripe_suffix(counter, 24)

    def _next_refund_id(self) -> str:
        counter = self.config.refund_counter
        self.config.refund_counter += 1
        return "re_" + _stripe_suffix(counter, 24)

    # ---- Catalog & curriculum (Thinkific) ---------------------------------

    @tool
    def list_products(self, name: Optional[str] = None, product_type: Optional[str] = None, limit: int = 25, page: int = 1) -> dict:
        """List the purchasable product catalog.

        Args:
            name: Optional product name filter (case-insensitive substring).
            product_type: Optional product type filter, e.g. course.
            limit: Maximum items per page.
            page: Page number.

        Returns:
            Thinkific list envelope with items and pagination meta.
        """
        items = []
        for product_id in sorted(self.config.products.keys()):
            product = self.config.products[product_id]
            if name is not None and name.lower() not in product.name.lower():
                continue
            if product_type is not None and product.product_type != product_type:
                continue
            items.append(product.model_dump())
        return self._pagination(items, limit, page)

    @tool
    def get_product(self, product_id: int) -> dict:
        """Get the full record for one product.

        Args:
            product_id: Thinkific product id.

        Returns:
            The product record.
        """
        if product_id not in self.config.products:
            return self._error("UNKNOWN_PRODUCT", f"Product {product_id} was not found.", product_id=product_id)
        return self.config.products[product_id].model_dump()

    @tool
    def list_product_chapters(self, product_id: int) -> dict:
        """List the curriculum chapters of a product, ordered by position.

        Args:
            product_id: Thinkific product id.

        Returns:
            Thinkific list envelope with the product's chapters.
        """
        if product_id not in self.config.products:
            return self._error("UNKNOWN_PRODUCT", f"Product {product_id} was not found.", product_id=product_id)
        chapters = sorted(
            [chapter.model_dump() for chapter in self.config.chapters.values() if chapter.product_id == product_id],
            key=lambda c: (c["position"], c["id"]),
        )
        return self._pagination(chapters, 25, 1)

    @tool
    def get_chapter(self, chapter_id: int) -> dict:
        """Get one chapter.

        Args:
            chapter_id: Thinkific chapter id.

        Returns:
            The chapter record.
        """
        if chapter_id not in self.config.chapters:
            return self._error("UNKNOWN_CHAPTER", f"Chapter {chapter_id} was not found.", chapter_id=chapter_id)
        return self.config.chapters[chapter_id].model_dump()

    @tool
    def list_chapter_contents(self, chapter_id: int) -> dict:
        """List the video lessons of a chapter, ordered by position.

        Args:
            chapter_id: Thinkific chapter id.

        Returns:
            Thinkific list envelope with the chapter's contents.
        """
        if chapter_id not in self.config.chapters:
            return self._error("UNKNOWN_CHAPTER", f"Chapter {chapter_id} was not found.", chapter_id=chapter_id)
        contents = sorted(
            [content.model_dump() for content in self.config.contents.values() if content.chapter_id == chapter_id],
            key=lambda c: (c["position"], c["id"]),
        )
        return self._pagination(contents, 25, 1)

    @tool
    def get_content(self, content_id: int) -> dict:
        """Get one lesson's detail.

        Args:
            content_id: Thinkific content id.

        Returns:
            The content record.
        """
        if content_id not in self.config.contents:
            return self._error("UNKNOWN_CONTENT", f"Content {content_id} was not found.", content_id=content_id)
        return self.config.contents[content_id].model_dump()

    # ---- Learner identity (Thinkific) -------------------------------------

    @tool
    def create_user(self, email: str, first_name: str, last_name: str, phone_number: Optional[str] = None) -> dict:
        """Register a new learner.

        Args:
            email: Unique learner email.
            first_name: Learner given name.
            last_name: Learner surname.
            phone_number: Optional contact number.

        Returns:
            The newly created user record.
        """
        normalized_email = email.strip()
        if not _EMAIL_PATTERN.match(normalized_email):
            return self._error("INVALID_EMAIL", f"{normalized_email} is not a valid email address.", email=normalized_email)
        for user in self.config.users.values():
            if user.email.lower() == normalized_email.lower():
                return self._error("EMAIL_TAKEN", f"{user.email} is already registered.", email=normalized_email)
        user_id = self.config.next_user_id
        self.config.next_user_id += 1
        now = self.config.current_time
        user = User(
            id=user_id,
            first_name=first_name,
            last_name=last_name,
            email=normalized_email,
            phone_number=phone_number,
            created_at=now,
            updated_at=now,
        )
        self.config.users[user_id] = user
        return user.model_dump()

    @tool
    def get_user(self, user_id: int) -> dict:
        """Get a learner by id.

        Args:
            user_id: Thinkific user id.

        Returns:
            The user record.
        """
        if user_id not in self.config.users:
            return self._error("UNKNOWN_USER", f"User {user_id} was not found.", user_id=user_id)
        return self.config.users[user_id].model_dump()

    @tool
    def search_users(self, email: Optional[str] = None, limit: int = 25, page: int = 1) -> dict:
        """Find learners by email.

        Args:
            email: Learner email to search by (case-insensitive).
            limit: Maximum items per page.
            page: Page number.

        Returns:
            Thinkific list envelope with matching users.
        """
        if email is None:
            items = []
        else:
            needle = email.strip().lower()
            items = [user.model_dump() for user in self.config.users.values() if user.email.lower() == needle]
            items.sort(key=lambda u: u["id"])
        return self._pagination(items, limit, page)

    # ---- Purchase (Stripe) ------------------------------------------------

    @tool
    def create_checkout_session(self, user_id: str, product_id: str, customer_email: Optional[str] = None, success_url: Optional[str] = None, cancel_url: Optional[str] = None) -> dict:
        """Open a $149 one-time Stripe Checkout for a user and product.

        Args:
            user_id: Thinkific user id as a string.
            product_id: Thinkific product id as a string.
            customer_email: Buyer email; defaults to the user's email.
            success_url: Thank-you URL; a default course URL is used when omitted.
            cancel_url: Course page URL; a default course URL is used when omitted.

        Returns:
            The created Checkout Session (status open, payment_status unpaid).
        """
        try:
            uid = int(user_id)
        except (TypeError, ValueError):
            return self._error("UNKNOWN_USER", f"User {user_id} was not found.", user_id=user_id)
        if uid not in self.config.users:
            return self._error("UNKNOWN_USER", f"User {user_id} was not found.", user_id=uid)
        try:
            pid = int(product_id)
        except (TypeError, ValueError):
            return self._error("UNKNOWN_PRODUCT", f"Product {product_id} was not found.", product_id=product_id)
        if pid not in self.config.products:
            return self._error("UNKNOWN_PRODUCT", f"Product {product_id} was not found.", product_id=pid)

        user = self.config.users[uid]
        email = customer_email if customer_email else user.email
        success = success_url if success_url else "https://therapeuticartsinstitute.com/thank-you?session_id={CHECKOUT_SESSION_ID}"
        cancel = cancel_url if cancel_url else "https://therapeuticartsinstitute.com/course/art-therapy-basics"

        session_id = self._next_session_id()
        payment_intent_id = self._next_payment_intent_id()

        session = CheckoutSession(
            id=session_id,
            status="open",
            payment_status="unpaid",
            url=f"https://checkout.stripe.com/c/pay/{session_id}",
            client_reference_id=str(uid),
            customer_email=email,
            payment_intent=payment_intent_id,
            metadata={"product_id": str(pid), "user_id": str(uid)},
            success_url=success,
            cancel_url=cancel,
            created=STRIPE_BASE_UNIX,
            expires_at=STRIPE_BASE_UNIX + STRIPE_EXPIRY_SECONDS,
        )
        payment_intent = PaymentIntent(
            id=payment_intent_id,
            status="requires_payment_method",
            payment_method=None,
            receipt_email=email,
            metadata={"session_id": session_id},
            created=STRIPE_BASE_UNIX,
        )
        self.config.checkout_sessions[session_id] = session
        self.config.payment_intents[payment_intent_id] = payment_intent
        return session.model_dump()

    @tool
    def get_checkout_session(self, session_id: str) -> dict:
        """Read the current status of a checkout session.

        Args:
            session_id: Stripe checkout session id.

        Returns:
            The Checkout Session record.
        """
        if session_id not in self.config.checkout_sessions:
            return self._error("UNKNOWN_SESSION", f"Session {session_id} was not found.", session_id=session_id)
        return self.config.checkout_sessions[session_id].model_dump()

    @tool
    def expire_checkout_session(self, session_id: str) -> dict:
        """Expire an open, unpaid checkout session.

        Args:
            session_id: Stripe checkout session id.

        Returns:
            The updated Checkout Session with status expired.
        """
        if session_id not in self.config.checkout_sessions:
            return self._error("UNKNOWN_SESSION", f"Session {session_id} was not found.", session_id=session_id)
        session = self.config.checkout_sessions[session_id]
        if session.status != "open":
            return self._error("SESSION_NOT_OPEN", f"Session {session_id} is not open.", session_id=session_id)
        session.status = "expired"
        return session.model_dump()

    @tool
    def complete_checkout(self, session_id: str, payment_method: str = "pm_card_visa") -> dict:
        """Simulate the buyer finishing the hosted Stripe page.

        Args:
            session_id: Stripe checkout session id.
            payment_method: Stripe test token; pm_card_visa succeeds, pm_card_declined declines.

        Returns:
            On success the completed Checkout Session; on decline the PaymentIntent
            in requires_payment_method state so the failed charge is observable.
        """
        if session_id not in self.config.checkout_sessions:
            return self._error("UNKNOWN_SESSION", f"Session {session_id} was not found.", session_id=session_id)
        session = self.config.checkout_sessions[session_id]
        if session.status == "expired":
            return self._error("SESSION_EXPIRED", f"Session {session_id} has expired.", session_id=session_id)
        if session.status != "open":
            return self._error("SESSION_NOT_OPEN", f"Session {session_id} is not open.", session_id=session_id)

        payment_intent = self.config.payment_intents[session.payment_intent]
        if payment_method == "pm_card_declined":
            payment_intent.status = "requires_payment_method"
            payment_intent.payment_method = "pm_card_declined"
            return payment_intent.model_dump()

        resolved = payment_method if payment_method else "pm_card_visa"
        payment_intent.status = "succeeded"
        payment_intent.payment_method = resolved
        session.status = "complete"
        session.payment_status = "paid"
        return session.model_dump()

    @tool
    def get_payment_intent(self, payment_intent_id: str) -> dict:
        """Read the underlying Stripe charge.

        Args:
            payment_intent_id: Stripe PaymentIntent id.

        Returns:
            The PaymentIntent record.
        """
        if payment_intent_id not in self.config.payment_intents:
            return self._error("UNKNOWN_PAYMENT_INTENT", f"PaymentIntent {payment_intent_id} was not found.", payment_intent_id=payment_intent_id)
        return self.config.payment_intents[payment_intent_id].model_dump()

    @tool
    def create_refund(self, payment_intent: str, amount: int = 14900, reason: str = "requested_by_customer") -> dict:
        """Refund a succeeded PaymentIntent.

        Args:
            payment_intent: Id of the succeeded PaymentIntent to refund.
            amount: Refund amount in cents; defaults to the full charge.
            reason: Refund reason.

        Returns:
            The created Refund with status succeeded.
        """
        if payment_intent not in self.config.payment_intents:
            return self._error("UNKNOWN_PAYMENT_INTENT", f"PaymentIntent {payment_intent} was not found.", payment_intent_id=payment_intent)
        pi = self.config.payment_intents[payment_intent]
        if pi.status != "succeeded":
            return self._error("PAYMENT_NOT_SUCCEEDED", f"PaymentIntent {payment_intent} is not succeeded.", payment_intent_id=payment_intent)
        remaining = pi.amount - self._refunded_total(payment_intent)
        if amount <= 0 or amount > remaining:
            return self._error(
                "REFUND_EXCEEDS_BALANCE",
                f"PaymentIntent {payment_intent} cannot be refunded for {amount} cents (remaining balance {remaining} cents).",
                payment_intent_id=payment_intent,
                amount=amount,
            )
        refund = Refund(
            id=self._next_refund_id(),
            amount=amount,
            payment_intent=payment_intent,
            reason=reason,
            created=STRIPE_BASE_UNIX,
        )
        self.config.refunds[refund.id] = refund
        return refund.model_dump()

    @tool
    def get_refund(self, refund_id: str) -> dict:
        """Get a refund by id.

        Args:
            refund_id: Stripe Refund id.

        Returns:
            The Refund record.
        """
        if refund_id not in self.config.refunds:
            return self._error("UNKNOWN_REFUND", f"Refund {refund_id} was not found.", refund_id=refund_id)
        return self.config.refunds[refund_id].model_dump()

    # ---- Enrollment & progress (Thinkific) --------------------------------

    @tool
    def create_enrollment(self, user_id: int, product_id: int) -> dict:
        """Grant course access after a paid checkout.

        Args:
            user_id: Thinkific user id of the learner.
            product_id: Thinkific product id of the course.

        Returns:
            The created Enrollment; an existing active enrollment is returned unchanged.
        """
        if user_id not in self.config.users:
            return self._error("UNKNOWN_USER", f"User {user_id} was not found.", user_id=user_id)
        if product_id not in self.config.products:
            return self._error("UNKNOWN_PRODUCT", f"Product {product_id} was not found.", product_id=product_id)
        existing = self._active_enrollment(user_id, product_id)
        if existing is not None:
            return existing.model_dump()
        if not self._has_paid_session(user_id, product_id):
            return self._error(
                "ENROLLMENT_REQUIRES_PAYMENT",
                f"User {user_id} has no completed, paid checkout session for product {product_id}.",
                user_id=user_id,
                product_id=product_id,
            )
        enrollment_id = self.config.next_enrollment_id
        self.config.next_enrollment_id += 1
        now = self.config.current_time
        enrollment = Enrollment(
            id=enrollment_id,
            user_id=user_id,
            product_id=product_id,
            created_at=now,
            updated_at=now,
            activated_at=now,
            expired_at=None,
            is_active=True,
            is_expired=False,
        )
        self.config.enrollments[enrollment_id] = enrollment
        return enrollment.model_dump()

    @tool
    def list_enrollments(self, user_id: Optional[int] = None, product_id: Optional[int] = None, limit: int = 25, page: int = 1) -> dict:
        """List enrollments, optionally filtered by user or product.

        Args:
            user_id: Optional learner id filter.
            product_id: Optional product id filter.
            limit: Maximum items per page.
            page: Page number.

        Returns:
            Thinkific list envelope with enrollments.
        """
        items = []
        for enrollment_id in sorted(self.config.enrollments.keys()):
            enrollment = self.config.enrollments[enrollment_id]
            if user_id is not None and enrollment.user_id != user_id:
                continue
            if product_id is not None and enrollment.product_id != product_id:
                continue
            items.append(enrollment.model_dump())
        return self._pagination(items, limit, page)

    @tool
    def get_enrollment(self, enrollment_id: int) -> dict:
        """Get one enrollment.

        Args:
            enrollment_id: Thinkific enrollment id.

        Returns:
            The Enrollment record.
        """
        if enrollment_id not in self.config.enrollments:
            return self._error("UNKNOWN_ENROLLMENT", f"Enrollment {enrollment_id} was not found.", enrollment_id=enrollment_id)
        return self.config.enrollments[enrollment_id].model_dump()

    @tool
    def delete_enrollment(self, enrollment_id: int) -> dict:
        """Revoke course access.

        Args:
            enrollment_id: Thinkific enrollment id.

        Returns:
            The updated Enrollment with is_active false.
        """
        if enrollment_id not in self.config.enrollments:
            return self._error("UNKNOWN_ENROLLMENT", f"Enrollment {enrollment_id} was not found.", enrollment_id=enrollment_id)
        enrollment = self.config.enrollments[enrollment_id]
        enrollment.is_active = False
        enrollment.updated_at = self.config.current_time
        return enrollment.model_dump()

    @tool
    def mark_content_complete(self, user_id: int, content_id: int) -> dict:
        """Record that a learner finished one video lesson.

        Args:
            user_id: Thinkific user id of the learner.
            content_id: Thinkific content id of the completed lesson.

        Returns:
            The created Completion; an existing completion for the pair is returned unchanged.
        """
        if user_id not in self.config.users:
            return self._error("UNKNOWN_USER", f"User {user_id} was not found.", user_id=user_id)
        if content_id not in self.config.contents:
            return self._error("UNKNOWN_CONTENT", f"Content {content_id} was not found.", content_id=content_id)
        product_id = self._product_of_content(content_id)
        if self._active_enrollment(user_id, product_id) is None:
            return self._error(
                "NOT_ENROLLED",
                f"User {user_id} is not enrolled in the product containing content {content_id}.",
                user_id=user_id,
                content_id=content_id,
            )
        existing = self._completion_for(user_id, content_id)
        if existing is not None:
            return existing.model_dump()
        completion_id = self.config.next_completion_id
        self.config.next_completion_id += 1
        now = self.config.current_time
        completion = Completion(
            id=completion_id,
            user_id=user_id,
            content_id=content_id,
            created_at=now,
            updated_at=now,
        )
        self.config.completions[completion_id] = completion
        return completion.model_dump()

    @tool
    def list_completions(self, user_id: Optional[int] = None, content_id: Optional[int] = None, limit: int = 25, page: int = 1) -> dict:
        """Audit completed lessons, optionally filtered by user or content.

        Args:
            user_id: Optional learner id filter.
            content_id: Optional content id filter.
            limit: Maximum items per page.
            page: Page number.

        Returns:
            Thinkific list envelope with completions.
        """
        items = []
        for completion_id in sorted(self.config.completions.keys()):
            completion = self.config.completions[completion_id]
            if user_id is not None and completion.user_id != user_id:
                continue
            if content_id is not None and completion.content_id != content_id:
                continue
            items.append(completion.model_dump())
        return self._pagination(items, limit, page)

    @tool
    def delete_completion(self, completion_id: int) -> dict:
        """Undo a mistaken lesson completion.

        Args:
            completion_id: Thinkific completion id.

        Returns:
            The removed Completion record.
        """
        if completion_id not in self.config.completions:
            return self._error("UNKNOWN_COMPLETION", f"Completion {completion_id} was not found.", completion_id=completion_id)
        completion = self.config.completions.pop(completion_id)
        return completion.model_dump()

    # ---- CE tracking & certificate (workspace) ----------------------------

    @tool
    def get_enrollment_progress(self, user_id: int, product_id: int) -> dict:
        """Report derived completion progress for an enrolled user and product.

        Args:
            user_id: Thinkific user id of the learner.
            product_id: Thinkific product id of the course.

        Returns:
            Progress summary with contents, minutes, and CE hours.
        """
        if user_id not in self.config.users:
            return self._error("UNKNOWN_USER", f"User {user_id} was not found.", user_id=user_id)
        if product_id not in self.config.products:
            return self._error("UNKNOWN_PRODUCT", f"Product {product_id} was not found.", product_id=product_id)
        if self._active_enrollment(user_id, product_id) is None:
            return self._error("NOT_ENROLLED", f"User {user_id} is not enrolled in product {product_id}.", user_id=user_id, product_id=product_id)
        total = len(self._contents_of_product(product_id))
        completed = self._completed_count(user_id, product_id)
        percent = (completed / total * 100.0) if total else 0.0
        minutes = completed * 60
        return {
            "user_id": user_id,
            "product_id": product_id,
            "product_name": self.config.products[product_id].name,
            "total_contents": total,
            "completed_contents": completed,
            "percent_complete": percent,
            "course_complete": completed == total,
            "minutes_completed": minutes,
            "ce_hours_earned": minutes // 60,
        }

    @tool
    def generate_certificate(self, user_id: int, product_id: int) -> dict:
        """Issue the 12-CE completion certificate at 100% progress.

        Args:
            user_id: Thinkific user id of the learner.
            product_id: Thinkific product id of the course.

        Returns:
            The issued Certificate; an existing certificate for the pair is returned unchanged.
        """
        if user_id not in self.config.users:
            return self._error("UNKNOWN_USER", f"User {user_id} was not found.", user_id=user_id)
        if product_id not in self.config.products:
            return self._error("UNKNOWN_PRODUCT", f"Product {product_id} was not found.", product_id=product_id)
        if self._active_enrollment(user_id, product_id) is None:
            return self._error("NOT_ENROLLED", f"User {user_id} is not enrolled in product {product_id}.", user_id=user_id, product_id=product_id)
        existing = self._certificate_for(user_id, product_id)
        if existing is not None:
            return existing.model_dump()
        total = len(self._contents_of_product(product_id))
        completed = self._completed_count(user_id, product_id)
        if total == 0 or completed != total:
            return self._error("COURSE_NOT_COMPLETE", f"User {user_id} has not completed product {product_id}.", user_id=user_id, product_id=product_id)
        user = self.config.users[user_id]
        product = self.config.products[product_id]
        number = self.config.next_certificate_number
        self.config.next_certificate_number += 1
        year = self.config.current_time[:4]
        certificate_id = f"TAI-CERT-{year}-{number:04d}"
        certificate = Certificate(
            certificate_id=certificate_id,
            user_id=user_id,
            product_id=product_id,
            product_name=product.name,
            ce_hours=12,
            completion_percent=100.0,
            issued_at=self.config.current_time,
            verification_url=f"https://therapeuticartsinstitute.com/verify/{certificate_id}",
            user=CertificateUser(id=user.id, first_name=user.first_name, last_name=user.last_name, email=user.email),
        )
        self.config.certificates[certificate_id] = certificate
        return certificate.model_dump()

    @tool
    def get_ce_summary(self, user_id: int) -> dict:
        """Show a learner's CE standing against ATCB and NBCC requirements.

        Args:
            user_id: Thinkific user id of the learner.

        Returns:
            Summary of earned CE hours and renewal positions.
        """
        if user_id not in self.config.users:
            return self._error("UNKNOWN_USER", f"User {user_id} was not found.", user_id=user_id)
        certificates = sorted(
            [cert for cert in self.config.certificates.values() if cert.user_id == user_id],
            key=lambda cert: cert.certificate_id,
        )
        courses = []
        earned = 0
        for cert in certificates:
            earned += cert.ce_hours
            courses.append(
                {
                    "product_id": cert.product_id,
                    "name": cert.product_name,
                    "ce_hours": cert.ce_hours,
                    "certificate_id": cert.certificate_id,
                    "completed": True,
                }
            )
        return {
            "user_id": user_id,
            "total_ce_hours_earned": earned,
            "courses": courses,
            "atcb": {
                "renewal_cycle_years": 5,
                "required_ce": 30,
                "earned_toward_renewal": earned,
                "remaining": max(0, 30 - earned),
            },
            "nbcc": {
                "recertification_cycle_years": 5,
                "required_clock_hours": 100,
                "earned_toward_recertification": earned,
                "remaining": max(0, 100 - earned),
            },
        }

    @tool
    def verify_certificate(self, certificate_id: str) -> dict:
        """Publicly verify a certificate by its identifier.

        Args:
            certificate_id: Certificate id returned by generate_certificate or get_ce_summary.

        Returns:
            The certificate details with valid true.
        """
        certificate = self.config.certificates.get(certificate_id)
        if certificate is None:
            return self._error("UNKNOWN_CERTIFICATE", f"No certificate found for {certificate_id}.", certificate_id=certificate_id)
        user = self.config.users.get(certificate.user_id)
        learner_name = f"{user.first_name} {user.last_name}" if user else "Unknown Learner"
        return {
            "certificate_id": certificate.certificate_id,
            "valid": True,
            "certificate": {
                "certificate_id": certificate.certificate_id,
                "learner_name": learner_name,
                "course": certificate.product_name,
                "ce_hours": certificate.ce_hours,
                "issued_at": certificate.issued_at,
            },
        }


TOOL_CLASS = ArtTherapyEnrollment
