import logging
from argparse import ArgumentParser


def main(args):
    logging.basicConfig(level=logging.INFO)


if __name__ == "__main__":
    parser = ArgumentParser(description="Decoding video to file")
    parser.add_argument(
        "--input-video", help="Input video file to decode", required=True)
    main(parser.parse_args())
