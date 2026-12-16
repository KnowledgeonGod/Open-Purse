.PHONY: test test-unit coverage lint run
test:
	pytest $(if $(APP),apps/$(APP)/tests,apps tests) --cov=apps --cov-report=term-missing
test-unit:
	pytest apps --cov=apps --cov-report=term-missing
coverage:
	pytest apps tests --cov=apps --cov-report=term-missing --cov-report=html
lint:
	ruff check .
run:
	python manage.py runserver
