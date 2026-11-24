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
