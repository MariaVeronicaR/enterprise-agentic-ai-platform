# DEPLOYMENT — Infraestructura y despliegue

> Relacionado: [ARCHITECTURE](ARCHITECTURE.md#adr-11--despliegue-en-dos-niveles) · [SECURITY](SECURITY.md#7-secretos-y-datos)
> Los costes son **órdenes de magnitud orientativos**: ⚠️ verificar con la AWS Pricing Calculator en tu región.

## 1. Entornos

| Entorno | Dónde | Propósito |
|---|---|---|
| `local` | Docker Compose en tu máquina | Desarrollo diario |
| `ci` | GitHub Actions (servicio Postgres) | Tests en cada PR |
| `demo` | AWS: 1 EC2 + Docker Compose (nivel 1), **efímero** | Enseñar la app en vivo (entrevistas) |
| `prod-like` | AWS: ECS Fargate + RDS (nivel 2, avanzado), **efímero** | Demostrar arquitectura cloud de producción |

### Estrategia de coste: AWS solo cuando aporta y nunca encendido "por si acaso"
- **Nivel 0 (por defecto, 0 USD):** la demo es local. Para el portfolio, un **vídeo de 2–3 minutos** y capturas en el README convencen igual o más que una URL que el reclutador probablemente no abra, y no generan coste ni riesgo de abuso.
- **Cuenta AWS en el plan Free:** las cuentas creadas desde el 15-07-2025 pueden elegir un *Free plan* con 100 USD de crédito inicial y hasta 100 USD más por completar actividades de onboarding. Dura 6 meses o hasta agotar el crédito, y **al terminar no empieza a cobrar**: hay que pasar explícitamente al plan de pago. Es la red de seguridad ideal para aprender. Algunos servicios no están disponibles en el plan Free, así que hay que comprobar los que necesites. ⚠️ Verificar condiciones vigentes en aws.amazon.com/free.
- **Cuándo crearla:** cuando llegues a la F6, no antes. El reloj de 6 meses empieza al registrarte.
- **Siempre:** AWS Budgets con alerta a 1 USD, `terraform destroy` o parar la EC2 al terminar cada sesión, y ningún NAT Gateway ni ALB encendido sin necesidad.
- **Demo pública con LLM de pago:** si la publicas, protege el tenant demo con presupuesto por run y por día, rate limiting y login obligatorio; sin eso, cualquiera puede gastar tu crédito.

## 2. Local

```mermaid
flowchart LR
    subgraph compose["docker compose"]
        FE["frontend<br/>vite dev :5173"]
        API["api<br/>uvicorn --reload :8000"]
        WK["worker<br/>python -m app.worker"]
        PG[("postgres<br/>imagen pgvector/pgvector:pg16")]
        MCPD["mcp-demo<br/>FastMCP :9000"]
    end
    FE --> API
    API --> PG
    WK --> PG
    WK --> MCPD
    WK -- "HTTP :11434" --> OLL["Ollama en el host<br/>LLM + embeddings locales"]
    WK -. HTTPS .-> EXT["Anthropic u OpenAI (puntual) · Langfuse Cloud"]
```

- Imagen **`pgvector/pgvector:pg16`** (o pg17): Postgres oficial con la extensión ya instalada.
- Una única imagen Docker del backend (multi-stage, `uv` para instalar dependencias, usuario no root). `api` y `worker` cambian solo el `command`.
- `make up`, `make migrate`, `make seed` (tenant demo + agente + KB de ejemplo), `make test` y `make eval`.
- Variables en `.env` (plantilla `.env.example` versionada sin secretos).
- Opcional: MinIO para emular S3; o el sistema de ficheros detrás de la interfaz `BlobStorage`.
- **Ollama se ejecuta en el host, no en Docker:** en un Mac, Ollama nativo usa la GPU de Apple Silicon y Docker no. Los contenedores acceden con `http://host.docker.internal:11434`.
- **Memoria con 8 GB de RAM:** limita Docker Desktop a ~2–3 GB (Postgres, API y worker caben de sobra), deja el frontend en `vite` nativo y usa un modelo de chat local de ≈ 3–4B parámetros. Para elegirlo, filtra por la etiqueta *tools* en el catálogo de Ollama. No tengas el modelo de chat y el de embeddings cargados a la vez si notas *swap*. MinIO es prescindible: usa el sistema de ficheros.

## 3. AWS — Nivel 1: Demo (recomendado para el MVP)

```mermaid
flowchart LR
    U[Usuario] --> CF["Caddy en EC2<br/>TLS automático (Let's Encrypt)"]
    subgraph EC2["EC2 pequeña (ARM/Graviton)"]
        CF --> FEs["frontend estático"]
        CF --> API[api]
        WK[worker]
        PG[("postgres + pgvector<br/>volumen EBS")]
    end
    API --> PG
    WK --> PG
    EC2 --> S3[("S3: documentos + backups pg_dump")]
    EC2 --> SM["SSM Parameter Store /<br/>Secrets Manager"]
```

- **Coste aproximado:** bajo (instancia pequeña + EBS + S3), del orden de 10–30 USD/mes. Se puede parar cuando no se use.
- **Pros:** se despliega en una tarde, es el mismo `docker-compose` que en local y el coste es muy bajo. **Contras:** un único punto de fallo, backups manuales (`pg_dump` programado a S3) y escalado vertical.
- Acceso de administración por **SSM Session Manager** (sin puerto 22 abierto).
- Despliegue: GitHub Actions construye las imágenes → ECR (o GHCR) → `ssm send-command` en la EC2 ejecuta `docker compose pull && docker compose up -d` → migraciones.
- Variante: Postgres en **RDS** (`db.t4g.micro`) en lugar de contenedor, con backups gestionados a cambio de algo más de coste. pgvector está soportado en RDS for PostgreSQL. ⚠️ Verificar la versión de pgvector disponible.

## 4. AWS — Nivel 2: Producción (avanzado)

```mermaid
flowchart TB
    U[Usuario] --> CFD["CloudFront"]
    CFD -- "/*" --> S3W[("S3: SPA estática")]
    CFD -- "/api/*" --> ALB["Application Load Balancer<br/>idle timeout ampliado para SSE"]
    subgraph VPC
        subgraph Public["Subredes públicas"]
            ALB
            NAT["NAT Gateway<br/>(o VPC endpoints)"]
        end
        subgraph Private["Subredes privadas"]
            API["ECS Fargate: api<br/>2 tareas"]
            WK["ECS Fargate: worker<br/>1-N tareas, escala por profundidad de cola"]
            RDS[("RDS PostgreSQL + pgvector<br/>Multi-AZ opcional")]
        end
    end
    ALB --> API
    API --> RDS
    WK --> RDS
    WK --> NAT --> EXT["LLMs · MCP · Langfuse"]
    API --> S3D[("S3: documentos")]
    WK --> S3D
    API & WK --> SM["Secrets Manager + KMS"]
    API & WK --> CW["CloudWatch Logs/Metrics<br/>+ ADOT/X-Ray (OTel)"]
```

| Componente | Servicio | Notas |
|---|---|---|
| Frontend | S3 + CloudFront (OAC) | SPA estática; CloudFront también enruta `/api/*` → mismo origen, sin CORS. |
| API | ECS Fargate detrás de ALB | Health check en `/readyz`. Ampliar el *idle timeout* del ALB (por defecto 60 s) y enviar pings SSE. |
| Worker | ECS Fargate (servicio aparte) | Autoescalado con una métrica propia (jobs pendientes) publicada en CloudWatch. *Graceful shutdown*: al recibir SIGTERM termina el nodo actual y libera el lease. |
| Base de datos | RDS PostgreSQL | Backups automáticos, cifrado y *Performance Insights*. |
| Secretos | Secrets Manager + KMS | Inyectados como secretos en la *task definition*. |
| Imágenes | ECR | Escaneo de vulnerabilidades. |
| IaC | **Terraform** (alternativa: AWS CDK en Python) | Terraform es más transversal en el mercado; CDK permite usar Python. Cualquiera es defendible: elige uno. |

**Coste y complejidad:** notablemente mayor. ALB, NAT Gateway y RDS tienen coste fijo mensual aunque no haya tráfico; el NAT Gateway suele ser la sorpresa. Para reducirlo: VPC endpoints para S3, ECR y Secrets, o tareas en subred pública con IP pública y security groups estrictos (*trade-off* de seguridad que conviene saber explicar). Recomendación: **desplegar el nivel 2 con Terraform, documentarlo y grabarlo, y destruirlo (`terraform destroy`) cuando no se use**. Para el portfolio vale tanto el código IaC como tenerlo encendido.

**Alternativas evaluadas:**
- **Amazon ECS Express Mode** (GA en noviembre de 2025; sin coste adicional, solo pagas los recursos subyacentes): a partir de una imagen crea el clúster, la *task definition*, el ALB, el autoescalado y el dominio, y todo queda editable en tu cuenta. Desde julio de 2026 admite *task definitions* propias. **Es un buen paso intermedio entre el nivel 1 y el 2** para el servicio API; el worker y la red siguen gestionándose con Terraform. Admite Terraform y CDK.
- **AWS App Runner:** **descartado**. No admite clientes nuevos desde el 30-04-2026 (AWS recomienda migrar a ECS Express Mode).
- **EKS:** excesivo para una persona.
- **Lambda:** no encaja con runs largos ni conexiones SSE.
- **Lightsail:** más simple, pero menos representativo de un entorno empresarial.

## 5. CI/CD con GitHub Actions

```mermaid
flowchart LR
    PR[Pull Request] --> L["lint + types<br/>ruff · mypy/pyright · eslint · tsc"]
    L --> T["tests<br/>pytest unit + integración<br/>(servicio pgvector)"]
    T --> B["build imágenes<br/>(sin push)"]
    M[merge a main] --> P["build + push ECR"]
    P --> D["deploy demo"]
    D --> S["smoke test<br/>/readyz + run con agente demo"]
    N["local: make eval<br/>(no en CI, por coste)"] --> E["DeepEval<br/>informe versionado en evals/reports"]
```

- **Autenticación GitHub → AWS con OIDC** (rol IAM asumido por el workflow): sin access keys de larga duración en los secretos del repositorio.
- **CI sin coste:** GitHub Actions es gratuito en repositorios públicos con los runners estándar, y el CI no llama a ningún LLM real (solo LLM falso).
- Las evals LLM se ejecutan en local (`make eval`) y su informe se versiona. Un test de CI puede comprobar que el informe del último commit de `prompts/` o `runtime/` no muestra regresión mayor que el umbral. En un entorno real, las evals se ejecutarían en CI nightly con las claves en *GitHub Environments* protegidos: saber explicarlo basta.
- Migraciones con Alembic como paso explícito del deploy (o una tarea ECS *one-off*), antes de arrancar la versión nueva. Las migraciones deben ser compatibles hacia atrás (*expand/contract*).
- Dependabot para dependencias y acciones; `pip-audit` y `npm audit` en CI.

## 6. Backups y recuperación
- Demo: `pg_dump` diario a S3 con retención de 7–30 días; **probar la restauración** al menos una vez.
- Producción: snapshots automáticos de RDS + PITR.
- Los documentos en S3 son la fuente: los chunks y embeddings se pueden regenerar (con coste).
