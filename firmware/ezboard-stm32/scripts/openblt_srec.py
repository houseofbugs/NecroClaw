"""Post-build script: convert firmware.elf to OpenBLT S-Record SDCARD/firmware.bin.

Matches TH3D Studio's official EZBoardV2-OpenBLT bootloader (offset 0x0800C000).
Copy `.pio/build/ezboard_v2/SDCARD/firmware.bin` to a FAT32 MicroSD card, insert
into the EZBoard V2, and power cycle to flash.
"""
import os
Import("env")


def make_openblt_srec(source, target, env):
    build_dir = env.subst("$BUILD_DIR")
    sdcard_dir = os.path.join(build_dir, "SDCARD")
    os.makedirs(sdcard_dir, exist_ok=True)
    elf_path = os.path.join(build_dir, env.subst("${PROGNAME}.elf"))
    out_path = os.path.join(sdcard_dir, "firmware.bin")
    objcopy = env.subst("$OBJCOPY")
    cmd = f'"{objcopy}" -O srec "{elf_path}" "{out_path}"'
    rc = env.Execute(cmd)
    if rc == 0:
        print(f"[NecroClaw] OpenBLT SD card image ready: {out_path}")


env.AddPostAction("$BUILD_DIR/${PROGNAME}.bin", make_openblt_srec)
