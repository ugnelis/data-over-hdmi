"""Compatibility entry point for the original script."""

if __package__:
    from .data_over_hdmi.decoder import convert_binary_video_to_file, main
else:
    from data_over_hdmi.decoder import convert_binary_video_to_file, main

__all__ = ["convert_binary_video_to_file", "main"]

if __name__ == "__main__":
    main()
