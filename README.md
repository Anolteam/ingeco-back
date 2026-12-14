# Backend - FastAPI Clean Architecture

Architecture basée sur la séparation stricte des responsabilités (Clean Architecture / Hexagonal) :

```
back/
├── app/
│   ├── api/            # Couche Présentation (Points d'entrée REST API)
│   │   ├── deps.py     # Injection de dépendances FastAPI
│   │   └── v1/
│   │       ├── endpoints/
│   │       │   ├── auth.py
│   │       │   ├── offers.py
│   │       │   └── projects.py
│   │       └── router.py
│   ├── core/           # Configuration globale, sécurité, exceptions et réponses enveloppes
│   │   ├── config.py
│   │   ├── exceptions.py
│   │   ├── responses.py
│   │   └── security.py
│   ├── repositories/   # Couche Données / Abstractions des accès (Interfaces + Implémentations)
│   │   ├── offer_repository.py
│   │   ├── memory_offer_repository.py
│   │   ├── mysql_offer_repository.py
│   │   ├── project_repository.py
│   │   ├── memory_project_repository.py
│   │   ├── user_repository.py
│   │   ├── memory_user_repository.py
│   │   └── mysql_user_repository.py
│   ├── schemas/        # Schémas de validation Pydantic v2 (DTOs)
│   │   ├── offer.py
│   │   ├── project.py
│   │   └── user.py
│   ├── services/       # Couche Métier / Use cases
│   │   ├── auth_service.py
│   │   ├── offer_service.py
│   │   └── project_service.py
│   └── main.py         # Factory de l'application FastAPI & middlewares
├── tests/              # Tests unitaires et d'intégration avec pytest & httpx
├── requirements.txt    # Dépendances Python
└── .env                # Variables d'environnement
```

## Démarrage rapide

1. **Activer l'environnement virtuel** :
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```
2. **Lancer le serveur de développement** :
   ```powershell
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```
3. **Documentation interactive Swagger** :
   - [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
4. **Installer les outils de dev** (tests, ruff, pylint) :
   ```powershell
   pip install -r requirements-dev.txt
   ```
5. **Tests + couverture (minimum 80 %)** :
   ```powershell
   pytest --cov=app --cov-branch --cov-report=term-missing --cov-fail-under=80
   ```
6. **Linting** :
   ```powershell
   ruff check .
   ruff format --check .
   pylint app tests
   ```

La CI GitHub (`.github/workflows/ci.yml`) exécute ces étapes : tests/couverture d'abord, puis lint.


## Tests d'intégration (front + back)

Le job integration de la CI (après tests et lint) clone le repo front (Anolteam/ingeco-front, même branche si elle existe, sinon `dev`), démarre ce back et lance les tests Playwright du front.

**Secret à ajouter dans ce repo** (*Settings → Secrets and variables → Actions*) :

| Secret | Contenu |
|---|---|
| `FRONT_REPO_TOKEN` | PAT fine-grained avec accès **Contents : Read** sur `Anolteam/ingeco-front` |

## Espace 8 — Agenda et Actualités

| Méthode | Route | Accès | Rôle |
| --- | --- | --- | --- |
| GET | `/api/v1/evenements` | public | Liste triée par date. Filtres : `type_evenement` (emploi, formation, culture, jeunesse, entrepreneuriat, numerique), `format_evenement`, `public_cible`, `date_min`, `date_max` (jours inclus), `search`, `a_venir` |
| GET | `/api/v1/evenements/{id}` | public | Détail (avec `nb_inscrits`, `places_restantes`, `complet`) |
| POST / PATCH / DELETE | `/api/v1/evenements[/{id}]` | partenaire, admin (modif. : admin ou créateur) | Gestion des événements (back-office) |
| POST | `/api/v1/evenements/{id}/inscription` | connecté | Inscription en un clic (refus si complet, déjà inscrit ou déjà commencé). Ajoute une démarche `inscription_evenement` dans l'historique (Espace 1) |
| DELETE | `/api/v1/evenements/{id}/inscription` | connecté | Annulation de l'inscription |
| GET | `/api/v1/evenements/inscriptions` | connecté | Mes inscriptions |
| GET | `/api/v1/actualites` | public | Actualités récentes d'abord. Filtres : `categorie` (article, alerte_recrutement, nouveaute_partenaire), `search` |
| GET | `/api/v1/actualites/{id}` | public | Détail |
| POST / PATCH / DELETE | `/api/v1/actualites[/{id}]` | partenaire, admin (modif. : admin ou auteur) | Gestion des actualités (back-office) |

Tables MySQL utilisées : `EVENEMENT_AGENDA`, `INSCRIPTION_EVENEMENT`, `ACTUALITE`. Les champs absents du schéma
(`format_evenement`, `intervenants`, `informations_acces`, `source`, `created_by`) sont conservés en mémoire par
l'adaptateur MySQL, comme pour les offres d'emploi. Les dates d'agenda sont des heures locales sans fuseau.
En mode mémoire, des événements de démonstration sont générés à partir de la date du jour.

## Espace 9 — Mobilité Inclusive & Module Chauffeur (`/api/v1/mobilite`)

- `GET/POST /api/v1/mobilite/points` : Cartographie des solutions de transport, vélos partagés, guichets Navigo Solidarité, garages et auto-écoles solidaires.
- `GET/POST /api/v1/mobilite/dispositifs` : Dispositifs d'aides (Navigo Solidarité, microcrédit véhicule, garages solidaires, aides au permis).
- `POST /api/v1/mobilite/diagnostics` & `GET /api/v1/mobilite/diagnostics/me` : Diagnostic mobilité personnalisé avec calcul d'itinéraire vers une formation excentrée.
- `POST /api/v1/mobilite/itineraire` : Calcul d'itinéraire routier (Base Adresse Nationale + OSRM avec repli déterministe local) et estimation tarifaire solidaire.
- `GET/POST /api/v1/mobilite/bons/me`, `/bons` : Gestion des bons de prise en charge (`BON_TRANSPORT`).
- `POST/GET /api/v1/mobilite/trajets`, `/trajets/me`, `/trajets/{id}/annuler`, `/trajets/{id}/evaluer` : Réservation, suivi temps réel, trajet calculé du chauffeur et évaluation.
- `GET/PUT /api/v1/mobilite/chauffeur/profil`, `PATCH /disponibilite`, `GET /courses`, `POST /courses/{id}/accepter|refuser|demarrer|terminer` : Espace opérationnel Chauffeur.
