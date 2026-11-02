# Backend - FastAPI Clean Architecture

Architecture basée sur la séparation stricte des responsabilités (Clean Architecture / Hexagonal) :

```
back/
├── app/
│   ├── api/            # Couche Présentation (Points d'entrée REST API)
│   │   ├── deps.py     # Injection de dépendances FastAPI
│   │   └── v1/
│   │       ├── endpoints/
│   │       └── router.py
│   ├── core/           # Configuration globale, exceptions et réponses enveloppes
│   │   ├── config.py
│   │   ├── exceptions.py
│   │   └── responses.py
│   ├── repositories/   # Couche Données / Abstractions des accès (Interfaces + Implémentations)
│   │   ├── project_repository.py
│   │   └── memory_project_repository.py
│   ├── schemas/        # Schémas de validation Pydantic v2 (DTOs)
│   │   └── project.py
│   ├── services/       # Couche Métier / Use cases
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
4. **Exécuter les tests** :
   ```powershell
   pytest -v
   ```
