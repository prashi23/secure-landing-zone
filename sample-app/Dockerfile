# checkov:skip=CKV_DOCKER_2:Distroless has no shell for a HEALTHCHECK; Kubernetes liveness/readiness probes check /healthz.
FROM golang:1.27.4 AS build
WORKDIR /src
COPY go.mod main.go ./
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /app .

# Distroless: no shell, no package manager, runs as non-root.
FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /app /app
USER nonroot:nonroot
EXPOSE 8080
ENTRYPOINT ["/app"]
