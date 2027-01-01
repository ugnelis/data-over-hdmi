"""Compatibility entry point for the original script."""

if __package__:
    from .data_over_hdmi.encoder import convert_file_to_binary_video, main
else:
    from data_over_hdmi.encoder import convert_file_to_binary_video, main

__all__ = ["convert_file_to_binary_video", "main"]

if __name__ == "__main__":
    main()
