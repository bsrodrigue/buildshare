# BuildShare Backend

Backend de la plateforme **BuildShare**, une solution de distribution d'applications Android pour les testeurs et parties prenantes.

## Stack Technique

- **Langage** : Python 3.14
- **Framework** : FastAPI
- **ORM** : SQLAlchemy 2.0
- **Auth** : JWT (python-jose)
- **Validation** : Pydantic v2
- **Tâches asynchrones** : Celery + RabbitMQ
- **Stockage** : Cloudflare R2 (boto3)
- **Base de données** : SQLite (Dev) / PostgreSQL (Prod)
- **Gestionnaire de paquets** : `uv`

## Architecture

Voir [les domaines et leurs dépendances](ARCHITECTURE.md) et [le guide de démarrage](../README.md).

## Installation & Lancement

### Prérequis

- [uv](https://github.com/astral-sh/uv)
- RabbitMQ (pour Celery)

### Installation

```bash
uv sync
```

### Lancement du serveur

```bash
npm run server
# ou
uv run uvicorn app.main:app --reload
```

### Worker Celery

```bash
uv run celery -A app.tasks.celery_app:celery_app worker -l info
# Dans un autre terminal, une instance pour la reprise et le nettoyage
uv run celery -A app.tasks.celery_app:celery_app beat -l info
```

### Qualité du code

```bash
npm run lint    # Ruff + Mypy
npm run format  # Ruff format
```

## Documentation API

Une fois le serveur lancé :

- **Swagger UI** : `/docs`
- **Redoc** : `/redoc`
- **OpenAPI JSON** : `/openapi.json`

## Variables d'environnement

Configurer `.env` à la racine du dépôt.

| Variable                | Description                       |
| ----------------------- | --------------------------------- |
| `DATABASE_URL`          | URL de connexion (défaut: sqlite) |
| `JWT_SECRET_KEY`        | Clé de signature JWT              |
| `CELERY_BROKER_URL`     | URL RabbitMQ pour Celery          |
| `CELERY_RESULT_BACKEND` | Backend de résultats Celery       |
| `R2_*`                  | Credentials Cloudflare R2         |
