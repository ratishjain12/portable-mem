from dataclasses import asdict, dataclass

KINDS = ("episodic", "semantic", "procedural")
GLOBAL_SCOPE = "global"
# Owner of everything in local mode (stdio, no auth). A hosted deployment
# creates real users; the local user simply has no data there.
LOCAL_USER = "local"


@dataclass(frozen=True)
class Caller:
    """Who is making a request, resolved by the transport (env var on stdio,
    verified token over HTTP), never by the model."""

    user_id: str = LOCAL_USER  # whose memories: the security boundary
    agent: str = "unknown"  # which client: provenance within that user
    session_id: str | None = None
    can_write: bool = True


@dataclass(frozen=True)
class Filter:
    # Every query is confined to one user; adapters must apply this first.
    user_id: str = LOCAL_USER
    # scope matches that scope plus global: "prefers pnpm" applies everywhere,
    # "uses Postgres 16" only in its project. Every adapter must honour this.
    scope: str | None = None
    kind: str | None = None
    # Agents want global memories alongside project ones; a dashboard showing
    # one project wants exactly that project.
    include_global: bool = True
    # Store-only: vector indexes don't carry provenance, so service.recall
    # applies it after fusion.
    agent: str | None = None

    def scopes(self) -> list[str] | None:
        if not self.scope:
            return None
        return [self.scope, GLOBAL_SCOPE] if self.include_global else [self.scope]


@dataclass(frozen=True)
class NewMemory:
    content: str
    kind: str = "semantic"
    scope: str = GLOBAL_SCOPE
    agent: str | None = None
    user_id: str = LOCAL_USER

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        if not self.content.strip():
            raise ValueError("content is empty")


@dataclass
class Memory:
    id: str
    content: str
    kind: str
    scope: str
    agent: str | None
    created_at: str
    user_id: str = LOCAL_USER
    score: float | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None and k != "user_id"}


@dataclass(frozen=True)
class Hit:
    id: str
    score: float  # higher is better; only comparable within one result list


@dataclass(frozen=True)
class Group:
    """Memory counts per (scope, kind, agent). One small aggregate query that
    the projects, integrations and overview views are all built from."""

    scope: str
    kind: str
    agent: str | None
    count: int
    first_at: str
    last_at: str


@dataclass(frozen=True)
class NewActivity:
    agent: str
    tool: str  # remember | recall | list_memories | forget
    scope: str | None = None
    detail: str | None = None  # recall query, or the memory id written/deleted
    results: int | None = None
    user_id: str = LOCAL_USER


@dataclass
class Activity:
    id: int
    at: str
    agent: str
    tool: str
    scope: str | None
    detail: str | None
    results: int | None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class ActivityGroup:
    agent: str
    tool: str
    count: int
    last_at: str


@dataclass(frozen=True)
class User:
    id: str
    email: str | None
    name: str | None
    created_at: str


@dataclass(frozen=True)
class ApiToken:
    """A personal access token. Only its hash is stored; `prefix` is the
    first characters, enough to recognise it in a list."""

    id: str
    user_id: str
    name: str
    agent: str
    prefix: str
    read_only: bool
    created_at: str
    last_used_at: str | None
