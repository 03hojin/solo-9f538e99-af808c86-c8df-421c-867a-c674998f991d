# syntax=docker/dockerfile:1
# Multi-stage build: compile the native solver with g++, then run the
# standard-library-only Python web service on a slim runtime image.
FROM gcc:12-bookworm AS builder
WORKDIR /src
COPY solver/ ./solver/
RUN make -C solver

FROM python:3.11-slim-bookworm AS runtime
WORKDIR /opt/oxs
# No third-party Python packages are required (stdlib http + ctypes only).
COPY --from=builder /src/solver/build/liboxsolver.so /opt/oxsolver/liboxsolver.so
COPY solver/oxygen_solver.h /opt/oxsolver/
COPY web/ ./web/
COPY scripts/ ./scripts/
RUN mkdir -p /opt/oxs/data
ENV OXS_LIB=/opt/oxsolver/liboxsolver.so \
    OXS_HOST=0.0.0.0 \
    OXS_PORT=8080 \
    OXS_DATA=/opt/oxs/data/recipes.json \
    PYTHONDONTWRITEBYTECODE=1
EXPOSE 8080
# Single CPU, bounded working memory (see mem_limit in docker-compose.yml).
CMD ["python3", "-I", "-c", "import sys; sys.path.insert(0,'/opt/oxs'); import web.server; web.server.main()"]
