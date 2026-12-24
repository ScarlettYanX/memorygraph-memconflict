import argparse
from runner import main

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--persona", action="append", required=True)
    main(parser.parse_args().persona)
