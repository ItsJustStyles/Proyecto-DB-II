import extract
import load
import transform

#esto es temporal hasta implementar airflow


def main() -> None:
    extract.main()
    transform.main()
    load.main()


if __name__ == "__main__":
    main()