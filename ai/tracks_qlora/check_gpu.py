"""Confirms that PyTorch can see the GPU and run work on it."""

import torch


def main() -> None:
    print(f"torch {torch.__version__}, built with CUDA {torch.version.cuda}")
    if not torch.cuda.is_available():
        raise SystemExit("CUDA is not available. Check the driver with nvidia-smi.")

    props = torch.cuda.get_device_properties(0)
    print(f"GPU: {props.name}, {props.total_memory / 2**30:.1f} GiB")
    print(f"Compute capability: {props.major}.{props.minor}")
    print(f"bf16 supported: {torch.cuda.is_bf16_supported()}")

    a = torch.randn(2048, 2048, device="cuda", dtype=torch.bfloat16)
    result = (a @ a).float().abs().mean().item()
    print(f"Matrix multiply on the GPU worked (mean |a@a| = {result:.2f})")


if __name__ == "__main__":
    main()
