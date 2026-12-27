# Rebuilds the results from the seed in a clean Linux environment. It does not serve the app: the server binds
# to 127.0.0.1 and answers only to localhost, because its personas are not authentication. See SECURITY.md.
#
#   docker build -t board-office .  then  docker run --rm board-office
#   docker build --target test -t board-office-tests .  then  docker run --rm board-office-tests
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1
RUN useradd --create-home --uid 10001 meridian
WORKDIR /app
COPY --chown=meridian:meridian . .
# There is no git in the image, so the revision comes in from outside.
ARG CODE_REVISION=unknown
ENV MERIDIAN_CODE_REVISION=$CODE_REVISION

FROM base AS test
RUN pip install --no-cache-dir "pytest>=8" "pytest-xdist>=3" "jsonschema>=4.20"
USER meridian
CMD ["python", "-m", "pytest", "-q", "-n", "2", "tests/unit", "tests/contracts", "tests/integration"]

FROM base AS demo
USER meridian
ENV MERIDIAN_OUT=/tmp/meridian MERIDIAN_DB=/tmp/meridian/meridian.db
CMD ["sh", "-c", "python -m meridian demo && python -m meridian scenarios && python -m meridian export"]
