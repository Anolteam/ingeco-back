# Architecture and System Context — ingeco-back

This document provides system, business, and architectural context for AI agents and engineers working on the `ingeco-back` repository.

---

## 1. Global Project Context: INGECO CONNECT

**INGECO CONNECT** is a multi-service territorial digital platform initiated by **INGECO TERRITOIRES**, an organization dedicated to vocational integration, social inclusion, and local economic development in **Seine-Saint-Denis (93), France**.

The platform provides a centralized, accessible digital counter structured around 9 interconnected functional spaces:
1. **Mon Espace Personnel** (User accounts, application tracking, bookmarks)
2. **Emploi et Opportunités** (Job listings, apprenticeships, career profiles in local growth sectors)
3. **Formation - Potentiel Réussite** (Training catalog, soft skills, digital inclusion, basic literacy)
4. **HUB JEUNESSE** (Youth aids 16–25, CV workshops, international mobility like Erasmus+)
5. **Espace de Travail & Accès Numérique** (Hardware reservation, digital tools, AI awareness)
6. **Services de Proximité - Direct Dépann'Age** (Home maintenance, solidarity errands, daily support)
7. **Entrepreneuriat** (Business creator journey, starter toolkits, local mentorship network)
8. **Agenda & Actualités** (Events, masterclasses, community news)
9. **Mobilité Inclusive & Transport Solidaire** (Solidarity transport vouchers, chauffeur tracking)

---

## 2. Role of the `back` Service

`ingeco-back` is the core backend API for INGECO CONNECT. It provides RESTful APIs consumed by the frontend (`ingeco-front`), implements business validation, and manages domain persistence.

### Architectural Model: Clean Architecture / Ports and Adapters
The codebase strictly adheres to Hexagonal / Clean Architecture to decouple core domain logic from external frameworks, databases, and delivery mechanisms:

```
back/
├── app/
│   ├── api/             # Primary / Inbound Adapters: FastAPI HTTP Routers & Dependency Injection
│   │   ├── deps.py      # Dependency injection providers (Repositories, Services, Current User)
│   │   └── v1/
│   │       ├── endpoints/ # Route handlers per domain resource (auth, offers, projects)
│   │       └── router.py  # Aggregator for v1 API routes
│   ├── core/            # Cross-cutting concerns: Config, security, envelope responses, error handling
│   │   ├── config.py    # Pydantic BaseSettings (environment variables)
│   │   ├── exceptions.py# Domain and HTTP custom exception classes
│   │   ├── responses.py # Standardized API response envelopes
│   │   └── security.py  # Password hashing (PBKDF2) & JWT HS256 signing/verification
│   ├── repositories/    # Secondary / Outbound Ports and Adapters
│   │   ├── offer_repository.py           # Abstract offer port (IOfferRepository)
│   │   ├── memory_offer_repository.py    # In-memory offer adapter (default / testing)
│   │   ├── mysql_offer_repository.py     # MySQL offer adapter aligned with db/init.sql
│   │   ├── project_repository.py         # Abstract base port (Protocol/ABC)
│   │   ├── memory_project_repository.py  # In-memory implementation (default / testing)
│   │   ├── user_repository.py            # Abstract user port (IUserRepository)
│   │   ├── memory_user_repository.py     # In-memory user adapter (default / testing)
│   │   └── mysql_user_repository.py      # MySQL adapter aligned with db/init.sql
│   ├── schemas/         # Data Transfer Objects (DTOs) via Pydantic v2
│   │   ├── offer.py     # Employment offer DTOs aligned with OFFRE_EMPLOI
│   │   ├── project.py   # Project request and response models
│   │   └── user.py      # User, profile specialization, login & token DTOs
│   ├── services/        # Application / Domain Layer: Business logic and use cases
│   │   ├── auth_service.py
│   │   ├── offer_service.py # Employment offer CRUD and RBAC (admin / creator)
│   │   └── project_service.py
│   └── main.py          # Application entrypoint, CORS configuration, exception handlers
├── tests/               # Pytest test suite (unit and integration)
└── requirements.txt     # Python production dependencies
```

---

## 3. Key Relationships and Ecosystem Interactions

- **Frontend (`ingeco-front`)**: Communicates with `ingeco-back` via `/api/v1/*`. All responses follow a standard envelope (`data`, `message`, `error`, `pagination`).
- **Database (`ingeco-db`)**: MySQL 8.0 relational schema holding core tables (`UTILISATEUR`, `USAGER`, `CHAUFFEUR`, `STRUCTURE_PARTENAIRE`, `BON_TRANSPORT`, `TRAJET_RESERVATION`, `VEHICULE`, etc.). The repository layer is designed to transition from `Memory*Repository` to SQLAlchemy / SQL-based repositories targeting MySQL.
- **Docker Compose (`ingeco-images`)**: Coordinates local development by mounting `../back` into a Python 3.12 container with Uvicorn reload enabled.

---

## 4. Architectural Rules and Non-Negotiables

1. **Dependency Inversion**:
   - `services` must depend only on repository abstractions defined in `repositories/`, never on database drivers directly.
   - `endpoints` must delegate business workflows to `services`, never perform raw database queries or direct persistence.
2. **Pydantic Validation**:
   - All inbound data payloads must be strictly validated using Pydantic v2 models in `schemas/`.
3. **Response Envelopes**:
   - API responses must use the envelope utilities from `app.core.responses`.
4. **Testing Threshold**:
   - Minimum test coverage of 80% is enforced (`pytest --cov=app --cov-fail-under=80`).
5. **Linting and Hygiene**:
   - Code must pass `ruff check .`, `ruff format --check .`, and `pylint app tests`.

---

## 5. Reference Files for Additional Detail
- [README.md](file:///C:/Users/Anolty_/Documents/playground/ingeco/back/README.md): Setup, testing commands, and local execution.
- [AGENTS.md](file:///C:/Users/Anolty_/Documents/playground/ingeco/back/AGENTS.md): Instructions and behavior guidelines for AI coding agents.
- [DESIGN.md](file:///C:/Users/Anolty_/Documents/playground/ingeco/back/DESIGN.md): Detailed design decisions, layer boundaries, and domain roadmap.
- [CONVENTIONS.md](file:///C:/Users/Anolty_/Documents/playground/ingeco/back/CONVENTIONS.md): Python, FastAPI, and Clean Architecture coding standards.
