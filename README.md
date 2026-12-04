# CloudOps Sentinel — Cloud-Native Digital Resource Exchange Platform

[![CI Pipeline](https://github.com/HetGangani/cloud-native-resource-exchange/actions/workflows/ci.yml/badge.svg)](https://github.com/HetGangani/cloud-native-resource-exchange/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python Version](https://img.shields.io/badge/Python-3.11%20%7C%203.12-blue)](https://www.python.org/)
[![Docker](https://img.shields.io/badge/Docker-Multi--Stage-blue?logo=docker)](Dockerfile)
[![Kubernetes](https://img.shields.io/badge/Kubernetes-HPA%20Ready-blue?logo=kubernetes)](k8s/)
[![Terraform](https://img.shields.io/badge/Terraform-1.5%2B%20(v1.0%20Archived)-purple?logo=terraform)](docs/v1.0-aws-infrastructure/infra/)

A production-pattern cloud-native digital resource exchange and publishing system designed to demonstrate end-to-end DevOps practices: automated CI/CD pipelines, containerization, Infrastructure as Code (Terraform), Kubernetes autoscaling (HPA), least-privilege cloud security, and automated security event response.

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Problem Statement and Objectives](#2-problem-statement-and-objectives)
3. [Architecture Diagram](#3-architecture-diagram)
4. [Technology Stack](#4-technology-stack)
5. [Repository Directory Structure](#5-repository-directory-structure)
6. [Prerequisites](#6-prerequisites)
7. [Local Setup with Docker Compose](#7-local-setup-with-docker-compose)
8. [Environment Configuration](#8-environment-configuration)
9. [Application Access URLs and Endpoints](#9-application-access-urls-and-endpoints)
10. [Core Application Features](#10-core-application-features)
11. [Database Migration Commands](#11-database-migration-commands)
12. [Automated Test Suite](#12-automated-test-suite)
13. [Health, Readiness, and Metrics Endpoints](#13-health-readiness-and-metrics-endpoints)
14. [Docker Operations Guide](#14-docker-operations-guide)
15. [Terraform Infrastructure Overview (Deferred v1.0)](#15-terraform-infrastructure-overview-deferred-v10)
16. [Kubernetes (Minikube) Deployment & HPA](#16-kubernetes-minikube-deployment--hpa)
17. [CI/CD Pipelines (GitHub Actions)](#17-cicd-pipelines-github-actions)
18. [Monitoring and Security Response Architecture](#18-monitoring-and-security-response-architecture)
19. [Troubleshooting Common Errors](#19-troubleshooting-common-errors)
20. [Security Notes and AWS Cost Warnings](#20-security-notes-and-aws-cost-warnings)
21. [Final Demonstration Checklist](#21-final-demonstration-checklist)
22. [Known Limitations and Future Improvements](#22-known-limitations-and-future-improvements)

---

## 1. Project Overview

**CloudOps Sentinel** is a secure, cloud-native digital resource exchange web application. It enables registered users to publish, search, and download digital knowledge resources (documents, guides, code snippets) while giving administrators moderation control over the content lifecycle.

Beyond the application layer, the project acts as an infrastructure testbed implementing real-world cloud engineering requirements:
- **Streaming S3 Storage**: File payloads stream directly between client requests and object storage without buffering on ephemeral host disks.
- **Relational Metadata Persistence**: Resource metadata, user accounts, and immutable audit logs are stored in PostgreSQL managed with Alembic migrations.
- **Containerization**: Multi-stage, non-root Docker builds running Gunicorn WSGI (active in v0.9 local Docker Compose stack).
- **Infrastructure as Code (Deferred v1.0)**: Archived modular Terraform definitions in `docs/v1.0-aws-infrastructure/infra/` targeting an isolated AWS VPC, private RDS PostgreSQL, private S3 bucket, ECR repository, and least-privilege IAM roles (not deployed or verified against live AWS in v0.9).
- **Container Orchestration**: Kubernetes manifests featuring rolling updates, liveness/readiness probes, and Horizontal Pod Autoscaling (HPA).
- **Automated Security Operations**: Structured failed-login event logging, CloudWatch metric filters, CloudWatch alarms, SNS notifications, and automated Lambda containment.

---

## 2. Problem Statement and Objectives

Deploying web services directly to virtual machines without isolation, orchestration, or observability creates critical reliability risks: configuration drift, unmonitored downtime, storage leakage, manual deploy errors, and unmitigated brute-force attacks.

### Key Objectives
1. **Packaging**: Package the application into a reproducible, hardened, minimal-footprint container image.
2. **Infrastructure Automation (Deferred v1.0)**: Archive reusable Terraform definitions in `docs/v1.0-aws-infrastructure/infra/` for future v1.0 AWS VPC, compute, database, and storage provisioning, while running v0.9 locally via Docker Compose (PostgreSQL 15 + MinIO).
3. **Pipeline Delivery**: Implement continuous integration (CI) with automated linting, migrations, tests, and smoke testing, coupled with a deployment pipeline (CD) gated by manual approval guards and OIDC authentication.
4. **Resilience & Scaling**: Ensure the application self-heals on crash, gates incoming traffic on deep readiness, and scales dynamically under CPU stress via Kubernetes HPA.
5. **Observability & Defense**: Provide Prometheus metrics, structured logs, and an automated event-driven pipeline that catches repeated authentication failures and alerts operators.

---

## 3. Architecture Diagram

```mermaid
flowchart TB
    subgraph ClientLayer ["Client & Ingress Layer"]
        User["Browser Client / Operator"]
        UI["Single Page Web UI (/ui)"]
        User -->|HTTP / REST| UI
    end

    subgraph AppHost ["Application Layer (Docker / EC2 / K8s)"]
        Gunicorn["Gunicorn WSGI (2 workers, 4 threads)"]
        FlaskCore["Flask Core App (run:app)"]
        UI --> Gunicorn
        Gunicorn --> FlaskCore

        subgraph Blueprints ["Modular Blueprints"]
            Auth["app/auth.py\n(JWT, Register, Login)"]
            Res["app/resources.py\n(Upload, Search, Moderate)"]
            Health["app/health.py\n(/health, /ready)"]
            Metrics["app/metrics.py\n(/metrics Prometheus)"]
        end

        FlaskCore --> Auth
        FlaskCore --> Res
        FlaskCore --> Health
        FlaskCore --> Metrics
    end

    subgraph DataLayer ["Data & Storage Layer"]
        PG[("PostgreSQL 15\n(RDS / Docker)\n[Private Subnet]")]
        S3[("AWS S3 / MinIO\n[Private Bucket]\n(AES256 Encrypted)")]

        Auth -->|Read / Write Users & Logs| PG
        Res -->|Metadata & Moderation| PG
        Res -->|Direct Stream upload_fileobj| S3
        Health -->|SELECT 1 ping| PG
        Health -->|head_bucket check| S3
    end

    subgraph ObservabilityLayer ["Monitoring & Security Response"]
        CWLogs["CloudWatch Logs\n(/aws/ec2/cloudops-sentinel/app)"]
        MetricFilter["Log Metric Filter\n(RepeatedLoginFailures)"]
        CWAlarm["CloudWatch Alarm\n(>= 5 failures / 5 min)"]
        SNSTopic["SNS Topic\n(cloudops-sentinel-alerts)"]
        LambdaMitigate["Lambda Function\n(auto_block_suspicious)"]

        Auth -.->|Structured LOGIN_FAILED logs| CWLogs
        CWLogs --> MetricFilter
        MetricFilter --> CWAlarm
        CWAlarm -->|Trigger| SNSTopic
        SNSTopic -.->|Future Invocation| LambdaMitigate
    end
```

---

## 4. Technology Stack

- **Backend Web Framework**: Python 3.11+, Flask 3.1, Flask-SQLAlchemy 3.1, Flask-Migrate 4.1
- **WSGI Production Server**: Gunicorn 21.2 (2 worker processes, 4 threads)
- **Database & ORM**: PostgreSQL 15, SQLAlchemy 2.0, Alembic 1.14+
- **Database Driver**: `psycopg2-binary` (explicit `postgresql+psycopg2://` dialect)
- **Object Storage**: AWS S3 / MinIO via `boto3` (streaming via `upload_fileobj`)
- **Authentication**: Stateless JSON Web Tokens (PyJWT 2.15+) with PBKDF2/SHA-256 password hashing
- **Frontend**: Vanilla JavaScript (ES6+), HTML5, CSS3 with glassmorphic styling, served via `/ui`
- **Testing**: Pytest 8.x/9.x, coverage reporting
- **Containers**: Docker Engine, Multi-Stage Builds, Docker Compose v2
- **Infrastructure as Code (Deferred v1.0)**: Terraform 1.5+ (AWS Provider ~> 5.0), archived under `docs/v1.0-aws-infrastructure/infra/`
- **Container Orchestration**: Kubernetes (compatible with Minikube / EKS), `autoscaling/v2`
- **CI/CD**: GitHub Actions, AWS OIDC Authentication

---

## 5. Repository Directory Structure

```text
.
├── .github/
│   └── workflows/
│       ├── ci.yml                 # Automated CI: test, migrate, smoke test, docker build
│       └── cd.yml                 # Gated CD: workflow_dispatch + CONFIRM guard, OIDC, EC2 deploy
├── app/
│   ├── __init__.py                # Flask application factory, blueprint registration
│   ├── admin.py                   # Admin-only Activity Logs API (/admin/activity-logs)
│   ├── auth.py                    # Authentication, JWT handling, access decorators
│   ├── config.py                  # Environment config, upload validation policy, URL normalization
│   ├── health.py                  # /health (liveness) and /ready (readiness) probe logic
│   ├── metrics.py                 # Prometheus /metrics endpoint and request timer hooks
│   ├── models.py                  # SQLAlchemy models: User, Resource, ActivityLog
│   ├── resources.py               # Resource upload validation, download, search, moderation, deletion
│   └── storage.py                 # S3 / MinIO client wrapper, presigned URLs, streaming
├── docs/
│   └── v1.0-aws-infrastructure/
│       └── infra/                 # Archived v1.0 AWS Terraform HCL definitions (deferred)
│           ├── ec2.tf             # Ubuntu 22.04 LTS host, gp3 volume, user-data bootstrap
│           ├── ecr.tf             # Elastic Container Registry with lifecycle policy
│           ├── iam.tf             # Scoped S3, CloudWatch Logs, and ECR instance profiles
│           ├── main.tf            # Terraform & AWS provider configuration, global variables
│           ├── monitoring.tf      # CloudWatch log groups, metric filters, alarms, SNS topic
│           ├── outputs.tf         # ECR URL, EC2 IP, RDS endpoint, S3 bucket outputs
│           ├── rds.tf             # Private PostgreSQL RDS db.t3.micro, subnet group
│           ├── s3.tf              # S3 bucket, public access block, AES256 encryption
│           ├── security.tf        # Security groups for EC2 (web/SSH) and RDS (private 5432)
│           └── vpc.tf             # VPC, 2 public subnets, 2 private subnets, routing
├── frontend/
│   └── index.html                 # Single-page web interface (served via /ui)
├── k8s/                           # Kubernetes manifests
│   ├── configmap.yaml             # Non-sensitive runtime environment variables
│   ├── deployment.yaml            # 2-replica RollingUpdate deployment, probes, resource limits
│   ├── hpa.yaml                   # HorizontalPodAutoscaler (2-10 replicas at 60% CPU)
│   ├── secret.yaml                # Secret template for credentials and encryption keys
│   └── service.yaml               # NodePort service mapping port 80 to container port 5000
├── lambda/
│   └── auto_block_suspicious.py   # Event-driven containment function for failed logins
├── migrations/                    # Alembic database schema revisions
│   ├── env.py                     # Alembic migration runner configuration
│   └── versions/                  # Revision scripts (fc06e80ff61b -> a82df1b94c30 -> 376311adf70d)
├── tests/                         # Pytest automated test suite (75 passing tests)
│   ├── conftest.py                # Fixtures, test client setup, test DB isolation logic
│   ├── test_auth.py               # Authentication and registration test cases
│   ├── test_existing_routes.py    # Core status and smoke test routes
│   ├── test_health.py             # Liveness and readiness failure isolation tests
│   ├── test_lambda.py             # Unit tests for Lambda security response parser
│   ├── test_observability.py      # Prometheus metrics and structured logging tests
│   ├── test_resources.py          # Publishing, search, pagination, and moderation tests
│   └── test_storage.py            # Boto3 streaming, presigning, and deletion mock tests
├── .dockerignore                  # Build context exclusions
├── .env.example                   # Environment configuration template (never commit real .env)
├── .gitignore                     # Git tracking exclusions
├── Dockerfile                     # Multi-stage production container build
├── docker-compose.yml             # Local development stack (App, PostgreSQL 15, MinIO)
├── load_test.py                   # Load generator script (refer to known limitations)
├── requirements.txt               # Pinned Python package dependencies
└── run.py                         # Application entrypoint
```

---

## 6. Prerequisites

Ensure the following tools are installed on your host system:

### Windows / macOS / Linux
- **Python**: Version `3.11` or `3.12` installed with `pip` and virtual environment support (`venv`).
- **Docker**: Docker Desktop (Windows/macOS) or Docker Engine + Docker Compose v2 (Linux). Ensure the Docker daemon is running.
- **Git**: Git 2.30+ command-line tools.
- **Terraform** *(Optional; deferred to v1.0 AWS deployment in `docs/v1.0-aws-infrastructure/infra/`, not required for local v0.9 app testing)*: Terraform CLI `1.5.0`+.
- **Kubernetes CLI** *(Optional for local app testing, required for K8s track)*: `kubectl` and `minikube` (with the `metrics-server` addon enabled).

---

## 7. Local Setup with Docker Compose

The fastest way to run the entire CloudOps Sentinel stack locally without incurring AWS charges is using Docker Compose. This starts the Flask web service, PostgreSQL 15, and MinIO (S3-compatible object storage).

```bash
# 1. Clone the repository
git clone https://github.com/HetGangani/cloud-native-resource-exchange.git
cd cloud-native-resource-exchange

# 2. Prepare local environment file
cp .env.example .env

# 3. Start containers in the background
docker compose up -d

# 4. Verify running services and health status
docker compose ps
```

Services exposed on host:
- **Flask Web Application**: [http://localhost:5000](http://localhost:5000)
- **Web User Interface**: [http://localhost:5000/ui](http://localhost:5000/ui)
- **PostgreSQL Database**: `localhost:5432`
- **MinIO S3 API**: `http://localhost:9000`
- **MinIO Web Console**: [http://localhost:9001](http://localhost:9001)

---

## 8. Environment Configuration

The application reads configuration exclusively from environment variables via `app/config.py`.

### Preparing `.env` from `.env.example`
Create a local `.env` file in the project root:
```bash
cp .env.example .env
```

> [!CAUTION]
> **Never commit your `.env` file to version control.** It contains local database credentials, cryptographic secret keys, and passwords. `.env` is explicitly ignored in [.gitignore](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/.gitignore).

### Key Variables Explained

| Variable | Description | Example / Default |
| :--- | :--- | :--- |
| `FLASK_APP` | Application entrypoint | `run.py` |
| `FLASK_ENV` | Environment mode (`development` or `production`) | `development` |
| `SECRET_KEY` | Cryptographic key for signing JWTs (minimum 32 characters) | *Random 32+ character string* |
| `DATABASE_URL` | SQLAlchemy URL for the **development** database | `postgresql+psycopg2://<user>:<password>@localhost:5432/resource_exchange` |
| `TEST_DATABASE_URL` | SQLAlchemy URL for the **dedicated test** database | `postgresql+psycopg2://<user>:<password>@localhost:5432/test_resource_exchange` |
| `S3_BUCKET_NAME` | S3 bucket name for resource payloads | `cloudops-sentinel-resources-dev` |
| `AWS_REGION` | AWS region for SDK calls | `us-east-1` |
| `AWS_ENDPOINT_URL` | Internal S3 endpoint (leave blank for AWS; `http://localhost:9000` for MinIO) | `http://localhost:9000` |
| `AWS_PUBLIC_ENDPOINT_URL`| Browser-accessible endpoint for presigned URLs | `http://localhost:9000` |
| `ADMIN_USERNAME` | Default bootstrap administrator username | `admin` |
| `ADMIN_PASSWORD` | Default bootstrap administrator password | `AdminSecretPass123` |
| `ADMIN_EMAIL` | Default bootstrap administrator email | `admin@sentinel.local` |

### Critical Distinction: Development vs. Test Databases
To prevent automated tests from truncating or altering development data:
- **`resource_exchange`**: Development database holding manual testing, migration, and application records.
- **`test_resource_exchange`**: Dedicated test database used exclusively by `pytest`.
- **Automatic Isolation Guard**: [tests/conftest.py](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/tests/conftest.py) includes `_resolve_test_db_uri()`. If `TEST_DATABASE_URL` is omitted, the test runner automatically diverts database targets from `/<dbname>` to `/test_<dbname>` (or in-memory SQLite), ensuring `pytest` **never connects to the development database**.

---

## 9. Application Access URLs and Endpoints

### Browser Routes
- **Platform Web UI**: `GET http://localhost:5000/ui`
- **Application Status**: `GET http://localhost:5000/`

### REST API Contracts (Verified against `app/`)

| Method | Endpoint | Auth Required | Description / Contract |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | No | Liveness probe: returns `{"status": "ok"}` (200). |
| `GET` | `/ready` | No | Readiness probe: executes `SELECT 1` (timeout 3s) and S3 `head_bucket` (timeout 2s/3s). Returns 200 or 503. |
| `GET` | `/metrics` | No | Prometheus metrics scrape target. |
| `POST` | `/auth/register` | No | Register regular user. JSON: `{"username", "email", "password"}` (201 Created). |
| `POST` | `/auth/login` | No | Login user or admin. JSON: `{"username", "password"}` or `{"email", "password"}` (200 OK + JWT token). |
| `GET` | `/auth/me` | User / Admin | Retrieve current authenticated user profile. |
| `POST` | `/auth/logout` | User / Admin | Client session logout confirmation. |
| `GET` | `/resources` | User / Admin | Search and browse approved resources. Params: `?query=`, `?status=`, `?page=`, `?per_page=`. |
| `GET` | `/resources/<id>` | User / Admin | Get resource details and presigned download URL (if approved, or requester is owner/admin). |
| `POST` | `/resources` | User / Admin | Multipart form upload (`title`, `description`, `file`). Streams file to S3, sets `status='pending'` (201 Created). |
| `PUT` | `/resources/<id>` | Owner / Admin | Update resource title and description metadata. |
| `PATCH` | `/resources/<id>/approve` | Admin Only | Moderation: approve resource (`status='approved'`). Rejected items require `{"reactivate": true}`. |
| `PATCH` | `/resources/<id>/reject` | Admin Only | Moderation: reject or revoke approval (`status='rejected'`). |
| `DELETE` | `/resources/<id>` | Owner / Admin | Deletes S3 object first, then deletes metadata row in database. |

---

## 10. Core Application Features

### 1. Direct-to-S3 File Streaming
Uploads streamed via `POST /resources` are passed directly to `boto3`'s `upload_fileobj()` in [app/storage.py](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/app/storage.py). The binary payload is streamed straight into object storage without buffering to host disk.

### 2. Time-Limited Presigned Download URLs
Private S3 objects are never exposed publicly. When an authorized user requests a resource via `GET /resources/<id>`, the backend generates an HMAC-signed presigned URL valid for 3600 seconds.

### 3. Moderation State Machine
Resources follow a strict lifecycle in [app/models.py](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/app/models.py) and [app/resources.py](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/app/resources.py):
- `pending`: Newly published files await administrative review.
- `approved`: Files visible to all authenticated users for search and download.
- `rejected`: Files blocked from general download. Direct approval of a rejected resource returns `400 Bad Request` unless explicitly called with `{"reactivate": true}`.

### 4. Audit & Activity Logging
Actions (`user_registered`, `login_failed`, `resource_published`, `resource_approved`, `resource_rejected`, `resource_deleted`, `access_denied`) are recorded in the `activity_logs` PostgreSQL table and written as structured log lines to stdout for CloudWatch ingestion.

---

## 11. Database Migration Commands

Alembic (via Flask-Migrate) tracks database schema versioning in [migrations/](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/migrations/).

To run migrations locally using your virtual environment:

```bash
# Activate virtual environment
# Windows:
.\venv\Scripts\activate
# Linux / macOS:
source venv/bin/activate

# Inspect current database schema revision
python -m flask --app run.py db current

# View available migration heads (Target: 376311adf70d)
python -m flask --app run.py db heads

# Upgrade database schema to the latest version
python -m flask --app run.py db upgrade

# Generate SQL statements without applying them (dry run)
python -m flask --app run.py db upgrade --sql fc06e80ff61b:376311adf70d

# Revert to a previous revision
python -m flask --app run.py db downgrade <revision_id>
```

---

## 12. Automated Test Suite

The test suite contains **75 automated tests** covering authentication, storage streaming, health checks, metrics, resource lifecycle, and Lambda parsing.

### Running Tests Locally

```bash
# 1. Activate virtual environment
.\venv\Scripts\activate

# 2. Run the complete test suite
python -m pytest -v

# 3. Run a specific test module
python -m pytest tests/test_auth.py -v
python -m pytest tests/test_resources.py -v
python -m pytest tests/test_health.py -v
```

### Dedicated Test Database Setup
Tests require a dedicated database separate from development data. To initialize the local test database:

```sql
-- Connect to local PostgreSQL instance
psql -U postgres -h localhost -p 5432
CREATE DATABASE test_resource_exchange;
```

Apply migrations to the test database:
```bash
# Windows PowerShell:
$env:DATABASE_URL="postgresql+psycopg2://postgres:<password>@localhost:5432/test_resource_exchange"
python -m flask --app run.py db upgrade

# Linux / macOS:
DATABASE_URL="postgresql+psycopg2://postgres:<password>@localhost:5432/test_resource_exchange" python -m flask --app run.py db upgrade
```

---

## 13. Health, Readiness, and Metrics Endpoints

Observability is built directly into the application layer:

### Liveness Probe (`GET /health`)
- Verifies that the Python process and Gunicorn workers are actively accepting requests.
- Returns HTTP 200 `{"status": "ok"}`.

### Readiness Probe (`GET /ready`)
- Checks connectivity to required runtime dependencies:
  - **Database**: Runs `SELECT 1` with a strict `3.0s` query timeout.
  - **Storage**: Runs `head_bucket` on S3/MinIO with a `2.0s` connect / `3.0s` read timeout and zero retries.
- Returns HTTP 200 `{"status": "ready", "database": "connected", "storage": "connected"}` if both pass.
- Returns HTTP 503 with sanitized failure messages if either service is unreachable, protecting database credentials from leaking in health output.

### Prometheus Metrics (`GET /metrics`)
- Exposes metrics in standard Prometheus text format:
  - `http_requests_total{endpoint, method, status_code}`
  - `http_request_duration_seconds_bucket{endpoint, method, status_code}`
- Request timers exclude the `/metrics` endpoint itself to prevent metric inflation from scrapers.

---

## 14. Docker Operations Guide

### Building the Image
The multi-stage [Dockerfile](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/Dockerfile) compiles dependencies in a builder stage and copies clean wheels into a slim runtime image:

```bash
docker build -t cloudops-sentinel:latest .
```

### Container Status and Logs

```bash
# Inspect running containers
docker compose ps

# View real-time logs from the web container
docker compose logs -f web

# View database container logs
docker compose logs -f db
```

### Safe Shutdown
To stop containers without losing database or file uploads:

```bash
# Safe stop: preserves named volumes
docker compose down
```

> [!WARNING]
> **Never run `docker compose down -v`** unless you explicitly intend to wipe out all local database tables and uploaded S3/MinIO objects.

---

## 15. Terraform Infrastructure Overview (Deferred v1.0)

> [!NOTE]
> **v0.9 vs. v1.0 Scope:** CloudOps Sentinel **v0.9** runs locally via Docker Compose (`sentinel-web`, `sentinel-postgres`, `sentinel-minio`) without provisioning AWS resources. The Terraform definitions previously at `infra/` have been archived under [docs/v1.0-aws-infrastructure/infra/](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/docs/v1.0-aws-infrastructure/infra/) for deferred **v1.0 AWS deployment** and have **not** been deployed to or verified against live AWS infrastructure.

### Archived v1.0 Architecture Components
- **Network ([vpc.tf](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/docs/v1.0-aws-infrastructure/infra/vpc.tf))**: Custom VPC with 2 public subnets and 2 private subnets across 2 Availability Zones. No NAT Gateways are provisioned to minimize ongoing cloud costs.
- **Security Groups ([security.tf](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/docs/v1.0-aws-infrastructure/infra/security.tf))**: Strict security group chaining: the RDS PostgreSQL instance accepts port 5432 ingress *only* from the EC2 application security group.
- **Compute ([ec2.tf](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/docs/v1.0-aws-infrastructure/infra/ec2.tf))**: Single `t3.micro` EC2 instance running Ubuntu 22.04 LTS with an encrypted gp3 root volume.
- **Database ([rds.tf](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/docs/v1.0-aws-infrastructure/infra/rds.tf))**: Managed single-AZ PostgreSQL 15 `db.t3.micro` in private subnets (`publicly_accessible = false`).
- **Storage ([s3.tf](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/docs/v1.0-aws-infrastructure/infra/s3.tf))**: Private S3 bucket with S3 Block Public Access enabled and default AES256 server-side encryption.
- **Registry ([ecr.tf](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/docs/v1.0-aws-infrastructure/infra/ecr.tf))**: Amazon ECR repository with scan-on-push and a lifecycle rule expiring untagged images.
- **IAM ([iam.tf](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/docs/v1.0-aws-infrastructure/infra/iam.tf))**: Instance profile with tightly scoped permissions (S3 read/write limited strictly to bucket ARN, CloudWatch Logs write, and ECR read-only).

### Terraform Validation Commands (Archived Directory)

```bash
cd docs/v1.0-aws-infrastructure/infra

# Check syntax and configuration validity
terraform fmt -check
terraform validate
```

> [!IMPORTANT]
> **Operational Note on SSH Access**: `docs/v1.0-aws-infrastructure/infra/security.tf` currently specifies `cidr_blocks = ["0.0.0.0/0"]` for port 22 SSH ingress. Before any future v1.0 `terraform apply`, update this rule with your specific administrative IP CIDR.

---

## 16. Kubernetes (Minikube) Deployment & HPA

Kubernetes manifests in [k8s/](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/k8s/) allow running the application on local Minikube or an EKS cluster.

### Deploying to Minikube

```bash
# 1. Start Minikube cluster
minikube start

# 2. Enable metrics-server (required for HPA CPU metrics)
minikube addons enable metrics-server

# 3. Configure secrets and apply manifests
kubectl apply -f k8s/configmap.yaml
kubectl apply -f k8s/secret.yaml
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/service.yaml
kubectl apply -f k8s/hpa.yaml

# 4. Check rollout status
kubectl rollout status deployment/sentinel-web

# 5. Access the service
minikube service sentinel-service
```

### Horizontal Pod Autoscaling (HPA)
[k8s/hpa.yaml](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/k8s/hpa.yaml) defines autoscaling from **2 to 10 replicas** when average CPU utilization exceeds **60%**:

```bash
# Monitor autoscaling in real time
kubectl get hpa sentinel-hpa --watch
```

> [!NOTE]
> **Status Disclosure on `load_test.py`**: The current load generator script ([load_test.py](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/load_test.py)) dispatches unauthenticated requests to `/resources?query=...`. Because `GET /resources` requires authentication, requests currently receive HTTP 401 and exit before executing database queries. While it generates network traffic, authenticated token injection is required before it can be used as a full database-stress load test.

---

## 17. CI/CD Pipelines (GitHub Actions)

### Continuous Integration ([.github/workflows/ci.yml](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/.github/workflows/ci.yml))
Triggered automatically on push and pull request to `main` and `master`:
1. Launches a PostgreSQL 15 service container.
2. Sets up Python 3.11 with pip caching.
3. Installs dependencies from `requirements.txt`.
4. Runs Alembic schema migrations against the service container (`flask db upgrade`).
5. Executes the 75-test Pytest suite.
6. Builds the Docker container image via Buildx.
7. Executes a container smoke test verifying `/health` response.

### Continuous Deployment ([.github/workflows/cd.yml](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/.github/workflows/cd.yml))
Gated by strict security controls to prevent unintended cloud changes:
- **No Deploy on Push**: Automated deployments on ordinary git push are disabled.
- **Manual Trigger with Approval Guard**: Can only be triggered via `workflow_dispatch` requiring the user to type `CONFIRM` in the `deploy_approval` input.
- **AWS OIDC Authentication**: Uses GitHub OIDC identity provider to assume an AWS IAM Role without storing long-lived AWS access keys.
- **Safe Database Migrations**: Spins up a transient Docker container on the target EC2 host to run `flask db upgrade` against private RDS before restarting the web container.

---

## 18. Monitoring and Security Response Architecture

### Suspicious Activity Detection Pipeline
1. **Logging (Implemented in v0.9)**: Repeated bad password attempts invoke `logger.warning(f"LOGIN_FAILED username='{identifier}' ip='{client_ip}'")` in [app/auth.py](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/app/auth.py) and write an `ActivityLog` entry viewable by admins via `GET /admin/activity-logs` and the Activity Logs UI.
2. **Metric Filter (Planned v1.0 AWS)**: `aws_cloudwatch_log_metric_filter.login_failed_filter` in [docs/v1.0-aws-infrastructure/infra/monitoring.tf](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/docs/v1.0-aws-infrastructure/infra/monitoring.tf) scans for `*LOGIN_FAILED*` and publishes the `LoginFailedCount` metric to `CloudOpsSentinel/Security`.
3. **CloudWatch Alarm (Planned v1.0 AWS)**: `aws_cloudwatch_metric_alarm.suspicious_login_alarm` triggers if $\ge 5$ failed attempts occur within 300 seconds.
4. **Notification (Planned v1.0 AWS)**: Publishes alert events to the `cloudops-sentinel-alerts` SNS topic.

### Implementation Status: Local v0.9 vs. Deferred v1.0 Cloud Resources
- **Implemented & Verified in v0.9**: Failed login logging, database audit logging (`ActivityLog`), admin Activity Logs API/UI, and unit-tested Python Lambda parser script ([lambda/auto_block_suspicious.py](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/lambda/auto_block_suspicious.py)).
- **Deferred / Unprovisioned v1.0 AWS Gaps**:
  - Terraform definitions in `docs/v1.0-aws-infrastructure/infra/` (including CloudWatch log group, metric filter, and alarm in `monitoring.tf`) are archived and have not been applied to AWS.
  - No `lambda.tf` exists in `docs/v1.0-aws-infrastructure/infra/` to declare the Lambda function or its IAM execution role.
  - No `aws_sns_topic_subscription` exists in `docs/v1.0-aws-infrastructure/infra/` to route SNS alerts to an email address or invoke the Lambda function.
  - The containment function in `auto_block_suspicious.py` currently logs containment actions; active security group revocation or account locking is not yet wired to live AWS APIs.

---

## 19. Troubleshooting Common Errors

### 1. `ModuleNotFoundError: No module named 'psycopg'`
- **Cause**: SQLAlchemy 2.0+ default dialect mismatch when given generic `postgresql://` URIs.
- **Fix**: Ensure your connection strings explicitly specify the `psycopg2` driver:
  `postgresql+psycopg2://user:pass@host:5432/dbname`. The application normalizes this in [app/config.py](file:///F:/CHARUSAT/SEM-5/SGP/cloud-native-resource-exchange/app/config.py).

### 2. `psycopg2.errors.UndefinedColumn: column users.email does not exist`
- **Cause**: Tests running against an unmigrated database schema.
- **Fix**: Run `python -m flask --app run.py db upgrade` on the target database before executing tests. Ensure tests target `test_resource_exchange`, not `resource_exchange`.

### 3. S3 Readiness Failure (`/ready` returns 503)
- **Cause**: MinIO or S3 bucket has not been created or is unreachable.
- **Fix**: Check `docker compose ps` to ensure MinIO is healthy. Verify `AWS_ENDPOINT_URL=http://localhost:9000` is set in `.env`.

### 4. Port 5000 / 5432 Already in Use
- **Cause**: Another local PostgreSQL server or development process is running on the host.
- **Fix**: Stop host PostgreSQL services (`net stop postgresql-x64-15` on Windows) or adjust port mappings in `docker-compose.yml`.

---

## 20. Security Notes and AWS Cost Warnings

### Security Best Practices
- **Password Policies**: User passwords must be 8–128 characters and include both letters and numbers.
- **S3 Bucket Lockdown**: The S3 bucket policy blocks all public ACLs and public policies. Files can only be downloaded via temporary HMAC presigned URLs.
- **SSH Exposure (Deferred v1.0 AWS)**: Restrict `ingress` on port 22 in `docs/v1.0-aws-infrastructure/infra/security.tf` from `0.0.0.0/0` to your specific IP address before provisioning cloud resources.

### AWS Cost Warnings & Guardrails (Deferred v1.0)
- **No Free-Lunch Guarantee**: Deploying the archived Terraform definitions in `docs/v1.0-aws-infrastructure/infra/` to AWS will incur real charges:
  - **RDS PostgreSQL (`db.t3.micro`)**: Free-tier eligible for 12 months; ~$12–$15/month outside free-tier.
  - **EC2 (`t3.micro`)**: Free-tier eligible (750 hours/month).
- **Cost Reduction Decisions in Archived Terraform**:
  - NAT Gateways are omitted from `docs/v1.0-aws-infrastructure/infra/vpc.tf` (saves ~$32/month).
  - Multi-AZ RDS is disabled (saves 50% on database costs).
- **Budget Alerts**: Always configure an AWS Budget with email alerts ($10–$25 threshold) in the AWS Billing Console before running `terraform apply` for v1.0.

---

## 21. Final Demonstration Checklist

Use this checklist to demonstrate the platform locally without incurring AWS charges:

- [ ] **Containers**: Run `docker compose up -d` and confirm all 3 services are healthy (`docker compose ps`).
- [ ] **Web UI**: Navigate to [http://localhost:5000/ui](http://localhost:5000/ui) and confirm page loads with glassmorphism styling.
- [ ] **Observability**: Visit `/health` (expect 200 `status: ok`), `/ready` (expect 200 `database: connected, storage: connected`), and `/metrics` (expect Prometheus metrics).
- [ ] **Registration & Auth**: Register a new user in the UI, log in, and verify JWT token generation.
- [ ] **Publishing**: Upload a resource with title, description, and file; verify direct S3/MinIO upload and metadata creation.
- [ ] **Moderation**: Log in as administrator (`admin`), locate the pending resource, approve it, and confirm the presigned download link activates.
- [ ] **Audit Trail**: Check the Activity Log table in the UI or database to verify audit records.
- [ ] **Automated Tests**: Execute `python -m pytest -v` in the virtual environment and verify all 75 tests pass.
- [ ] **Clean Teardown**: Run `docker compose down` to stop containers safely without deleting persistent volumes.

---

## 22. Known Limitations and Future Improvements

1. **`load_test.py` Authentication Gap**: The load generator currently sends unauthenticated requests. Future update: Add `--username` and `--password` flags to acquire a JWT token before dispatching requests, ensuring queries exercise database search indexes.
2. **Terraform Lambda Automation (Deferred v1.0)**: `lambda/auto_block_suspicious.py` is implemented and unit-tested, but no `lambda.tf` exists in `docs/v1.0-aws-infrastructure/infra/`. Future v1.0 update: Add `docs/v1.0-aws-infrastructure/infra/lambda.tf` with an `aws_lambda_function` resource and SNS subscription wiring.
3. **SNS Alert Delivery (Deferred v1.0)**: Add an `aws_sns_topic_subscription` resource to deliver CloudWatch alarms directly to an operator email address.
4. **AWS Budget Resource (Deferred v1.0)**: Define an `aws_budgets_budget` resource in Terraform to automate cost threshold alerts at $15 and $25.
5. **Host Metric Collection (Deferred v1.0)**: Install the CloudWatch Unified Agent in `docs/v1.0-aws-infrastructure/infra/ec2.tf` `user_data` to collect memory and disk utilization metrics on EC2.

---

*Authored for the CloudOps Sentinel Project · Maintained by Het Gangani*
