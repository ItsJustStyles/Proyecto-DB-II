docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build keycloak redis db_test app_test
docker compose exec app_test python -m pytest -v  