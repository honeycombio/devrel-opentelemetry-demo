FROM docker.io/library/node:26.15.1-slim@sha256:733cc443cf6497f7bbaa3e522c0367f36a806b53713eae68cbc28bfbc5e8849b AS builder

WORKDIR /usr/src/app/

COPY ./src/llm-evals/package.json package.json
COPY ./src/llm-evals/package-lock.json package-lock.json

RUN npm ci

COPY ./src/llm-evals/tsconfig.json tsconfig.json
COPY ./src/llm-evals/src/ src/

RUN npx tsc

# -----------------------------------------------------------------------------

FROM docker.io/library/node:26.15.1-slim@sha256:733cc443cf6497f7bbaa3e522c0367f36a806b53713eae68cbc28bfbc5e8849b AS deps

WORKDIR /usr/src/app/

COPY ./src/llm-evals/package.json package.json
COPY ./src/llm-evals/package-lock.json package-lock.json

RUN npm ci --omit=dev

# -----------------------------------------------------------------------------

FROM gcr.io/distroless/nodejs26-debian13:nonroot@sha256:1999add58ac3e8267655ac284abb7a518edd4bc39c2d41fa77beb50844421661

WORKDIR /usr/src/app/

COPY --from=builder /usr/src/app/dist/ dist/
COPY --from=deps /usr/src/app/node_modules/ node_modules/
COPY ./src/llm-evals/opentelemetry.js opentelemetry.js

CMD ["--require=./opentelemetry.js", "dist/index.js"]
