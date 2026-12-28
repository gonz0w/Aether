# Q35 PCI experiment

[Issue 614](https://github.com/gonz0w/Aether/issues/614) covers one disposable
BSP-only test. Build with pinned boot dependencies and Zig 0.16.0.

```sh
zig build -Dsmp=false -Dedu-test=true
shasum -a 256 zig-out/aether.iso
```

After separate source and image review and execution approval, run
`python3 scripts/edu_smoke.py <reviewed-sha256>` once. The 30-second launcher
uses QEMU 11.1.1 TCG, 256 MiB, temporary OVMF variables and optical media,
no network, host disk or passthrough. Stop and diagnose on failure. Do not
install this kernel or boot it on physical hardware.

The BSP checks [EDU](https://www.qemu.org/docs/master/specs/edu.html)
at 00:05.0, maps one supervisor UC/NX page each for BAR0, VT-d and xAPIC,
and checks register inversion. The fixed Q35 addresses and legacy three-level
[VT-d model](https://github.com/qemu/qemu/blob/v11.1.1/hw/i386/intel_iommu.c)
are fixture assumptions. Bus mastering starts only after translation is on.
One page at IOVA 0x1000 permits a 256-byte round trip with one acknowledged
completion MSI. Writes to a guard physical address and the revoked IOVA
after global IOTLB invalidation must each produce a fresh matching requester,
address and write fault with all 4096 canary bytes intact. All stages in
order and debug exit 33 are required. Storage stays reserved until VM exit.

This does not qualify ACPI discovery, interrupt remapping, device reset,
safe reuse after in-flight DMA, user-space capability grants or GPU operation.
The next step toward #50 is a scoped service boundary with teardown tests.
Keep the default framebuffer path for the desktop.
