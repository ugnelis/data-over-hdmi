import logging
from argparse import ArgumentParser


def main(args):
    logging.basicConfig(level=logging.INFO)


if __name__ == "__main__":
    parser = ArgumentParser(description="Encoding file to video")
    parser.add_argument(
        "--input-file", help="Input file to encode", required=True)
    parser.add_argument(
        "--output-video", help="Output video file", required=True)
    main(parser.parse_args())
