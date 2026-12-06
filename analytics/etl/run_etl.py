import extract
import load
import transform



def main() -> None:
    extract.main()
    transform.main()
    load.main()


if __name__ == "__main__":
    main()