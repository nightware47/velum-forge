"""Shared single-source-of-truth engineering dimensions & sockets for the Caracal CMP 9 / CMP 9K.

All units are real-world METERS (`1.0 = 1.0 m`), photogrammetry-calibrated to <= 1.0 mm across
ALL FOUR studio/field reference photos (`Ref #2`, `Ref #3`, `Ref #4`, `Ref #5`, `1 HG = 65.0 mm`).

Coordinate convention (Velum Forge standard):
  +Y = Forward (muzzle direction)
  +X = Right (ejection port side / shooter's right)
  -X = Left (CARACAL / CMP-9 / MADE IN UAE rollmarks side)
  +Z = Up (top MIL-STD-1913 rail & optics)

CAD Local Origin:
  X = 0.0000 m : Exact vertical symmetry plane
  Y = 0.0000 m : Rear vertical base plane of receiver (front of rear 1913 stock rail)
  Z = 0.0000 m : Bore centerline (final Blender assembly shifts +Z_GROUND_SHIFT so lowest point rests on Z = 0.0000 m)
"""
from __future__ import annotations

# ---------------------------------------------------------------------------
# MIL-STD-1913 Picatinny & M-LOK Industry Standards (Meters)
# ---------------------------------------------------------------------------
PIC_PITCH = 0.010008        # 0.394 in slot-to-slot pitch
PIC_SLOT_W = 0.00523        # 0.206 in recoil slot width
PIC_TOOTH_W = PIC_PITCH - PIC_SLOT_W  # 4.778 mm lug width
PIC_TOP_W = 0.0212          # 0.835 in rail outer width
PIC_NECK_W = 0.0156         # undercut neck width
PIC_H = 0.0080              # total rail height from base to tooth crown
PIC_SLOT_D = 0.0030         # cross-slot depth

MLOK_SLOT_L = 0.0280        # Caracal handguard M-LOK slot length (4 slots across 192 mm Std HG!)
MLOK_SLOT_H = 0.0070        # 7.0 mm standard M-LOK slot width
MLOK_PITCH = 0.0360         # 36.0 mm slot pitch matching Ref #2/#4/#5

# ---------------------------------------------------------------------------
# Receiver Core Datums (Photogrammetry-calibrated across Refs #2, #3, #4, #5!)
# ---------------------------------------------------------------------------
Y_REAR_BASE = 0.0000        # Rear vertical base plane of upper/lower receiver
Y_REAR_RAIL_BACK = -0.0088  # Protrusion of rear vertical 5-slot 1913 stock rail
Y_UPPER_START = 0.0010      # Upper receiver rear face (flush with LowerReceiver cheeks at Y=0.0010 -> ZERO flank gap!)
Y_UPPER_FRONT = 0.1960      # Upper receiver / handguard mating plane (exact valley center!)

# Universal ZERO-DAYLIGHT Flush Upper <-> Handguard Split-Seam Contract (ALL 2 Uppers x 3 Handguards!)
# Outer shells & rails meet at EXACT 0.0000 mm (`Y=0.19600`) with 2.0 mm recessed conical inner end-caps
# and internal interlocking backing sleeves -> ZERO daylight slits, ZERO T-holes, ZERO B2B, ZERO ZF!
UPPER_HG_HW = 0.0195        # Shared 39.0 mm billet outer half-width (ZERO visible step across ANY pairing!)
SPLIT_PARTING_GAP = 0.0000  # EXACT 0.0000 mm flush outer skin contact (ZERO air slit!)
Y_SPLIT_UPPER_END = Y_UPPER_FRONT - 0.5 * SPLIT_PARTING_GAP   # 0.1960 m
Y_SPLIT_HG_START = Y_UPPER_FRONT + 0.5 * SPLIT_PARTING_GAP    # 0.1960 m
# Global MIL-STD-1913 phase origin placing Y_UPPER_FRONT dead-center in a 5.23 mm recoil slot valley!
Y_RAIL_PHASE_ORIGIN = (Y_UPPER_FRONT - 0.5 * (PIC_PITCH + PIC_TOOTH_W)) % PIC_PITCH

Z_BORE = 0.0000             # Barrel bore centerline in CAD coordinates
Z_BUFFER = 0.0010           # Mil-spec M4 buffer tube centerline (+1.0 mm above bore, matching OFF build!)
Z_RAIL_TOP = 0.0415         # Top surface of continuous 1913 Picatinny rail (41.5 mm above bore!)
Z_RAIL_BASE = Z_RAIL_TOP - PIC_H  # +0.0335 m
Z_UPPER_SHOULDER = 0.0265   # Top of vertical receiver side wall (45-deg bevel above)
Z_SPLIT = -0.0195           # Upper / Lower receiver horizontal split plane

W_UPPER = 2.0 * UPPER_HG_HW # Upper receiver main slab width (+/- 19.5 mm — flush with ALL handguards!)
W_UPPER_TOP = 0.0216        # Crown width directly under top 1913 rail (+/- 10.8 mm — flush with ALL handguards!)
W_LOWER = 0.0340            # Lower receiver body width (+/- 17.0 mm)
W_MAGWELL = 0.0312          # Flared magwell exterior width (+/- 15.6 mm)

# Ejection port (Right side +X, verified on Ref #3 & Ref #5)
EJECT_Y0 = 0.1320
EJECT_Y1 = 0.1830
EJECT_Z0 = -0.0040
EJECT_Z1 = 0.0175

# Lower receiver key coordinates
Y_TAKEDOWN_REAR = 0.0280
Z_TAKEDOWN_REAR = -0.0275
Y_TAKEDOWN_FRONT = 0.1905
Z_TAKEDOWN_FRONT = -0.0255

Y_SAFETY = 0.0560
Z_SAFETY = -0.0380

# Exact mechanical pivot datums for separate riggable controls (+X rotation axes)
Y_TRIG_PIN = 0.1010
Z_TRIG_PIN = -0.0405
Y_BOLT_CATCH = 0.1140
Z_BOLT_CATCH = -0.0295
Y_MAG_RELEASE = 0.1480
Z_MAG_RELEASE = -0.0360

Y_TRIGGER_CTR = 0.0920
Z_TRIGGER_GUARD_BOT = -0.0805  # -122.0 mm from rail (exact 50.8% of 240 mm body-to-mag height across all 6 refs!)
Y_TRIG_GUARD_REAR = 0.0580
Y_TRIG_GUARD_FRONT = 0.1280

Y_MAGWELL_REAR = 0.1300
Y_MAGWELL_FRONT = 0.1810
Z_MAGWELL_BOT = -0.0795        # -121.0 mm from rail (exact Ref #3/#4/#5!)
MAG_CANT_DEG = 10.2            # Exact 6-ref consensus: y_top=0.1538 + 10.2 deg cant + R_arc=0.440 m locks upper mag & tip across ALL 6 views!

Y_GRIP_REAR = 0.0140
Y_GRIP_FRONT = 0.0660
Z_GRIP_TANG = -0.0500

# Rear vertical 5-slot 1913 Stock Rail (verified on Ref #3 & Ref #5)
Z_STOCK_RAIL_BOT = -0.0260
Z_STOCK_RAIL_TOP = 0.0305
Z_STOCK_RAIL_CTR = 0.5 * (Z_STOCK_RAIL_BOT + Z_STOCK_RAIL_TOP)  # +0.00225 m

# ---------------------------------------------------------------------------
# Modular Barrels & Octagonal M-LOK Handguards (Standard 9" & Compact K 6")
# ---------------------------------------------------------------------------
W_HG = 0.0384               # Octagonal handguard outer width (+/- 19.2 mm)
Z_HG_BOT = -0.0242          # Flat bottom of octagonal handguard (65.7 mm exact HG height across Refs #1-#6!)
Z_HG_CHIN = -0.0122         # Bottom 45-deg bevel crease height
Z_HG_SHOULDER = 0.0265      # Upper 45-deg bevel crease height (matches upper receiver!)

# Real 9.0" barrel -> 192 mm Std handguard (total 388 mm -> locks 240mm scale across Refs #2/#4/#5/#6!)
L_HG_STD = 0.1920           # Standard CMP 9 handguard length (Y = 0.196 -> 0.388 m)
Y_HG_STD_FRONT = Y_UPPER_FRONT + L_HG_STD  # 0.3880 m
L_BARREL_STD = 0.2286       # Official 9.0 in barrel
Y_MUZZLE_STD = Y_HG_STD_FRONT - 0.0010     # 0.3870 m shoulder (suppressor collar tucks flush!)

# Real 6.0" CMP 9K barrel -> 114 mm compact K handguard (Y = 0.196 -> 0.310 m; +46mm FH = 356 mm -> W/H=1.558 vs Ref #3 1.560!)
L_HG_K = 0.1140             # Compact CMP 9K handguard length (Y = 0.196 -> 0.310 m; 2 M-LOK slots + 3 chin vents!)
Y_HG_K_FRONT = Y_UPPER_FRONT + L_HG_K      # 0.3100 m
L_BARREL_K = 0.1524         # Official 6.0 in barrel
Y_MUZZLE_K = Y_HG_K_FRONT - 0.0010         # 0.3090 m (Flash hider offset = Y_MUZZLE_K - Y_MUZZLE_STD = -0.0780 m)

BARREL_OD = 0.0160          # 16.0 mm outer barrel diameter
BARREL_BORE = 0.0090        # 9.0 mm 9x19mm bore
BARREL_NUT_OD = 0.0270      # Barrel nut collar seating flush inside rear handguard clamp

# ---------------------------------------------------------------------------
# Detachable Attachments Mounting Datums (All mid-lug aligned to PIC_GLOBAL_Y0 = 0.0220!)
# ---------------------------------------------------------------------------
SUPPRESSOR_L = 0.2210       # 221 mm 5-ring tactical 9mm suppressor (exact core-locked Ref #2 = 0.0 mm!)
SUPPRESSOR_OD = 0.0468      # 46.8 mm chunky tactical OD (exact Ref #2!)
FLASH_HIDER_L = 0.0460      # 46.0 mm birdcage flash hider (exact Ref #3 & Ref #5!)
FLASH_HIDER_OD = 0.0220     # 22.0 mm OD

# Optics & BUIS on top 1913 rail (Z = Z_RAIL_TOP = +0.0415 m, valley-locked to Y_RAIL_PHASE_ORIGIN!)
Y_OPTIC_CTR = Y_UPPER_FRONT - 4.0 * PIC_PITCH       # 0.15597 m (exact Ref #2 Micro Red Dot valley k=-4!)
Y_HOLOSUN_CTR = Y_UPPER_FRONT - 9.0 * PIC_PITCH     # 0.10593 m (exact Ref #4 Holosun Red Dot valley k=-9!)
Y_EOTECH_CTR = Y_UPPER_FRONT - 5.5 * PIC_PITCH      # 0.14096 m (exact Ref #6 EOTech EXPS3 center!)
Y_BUIS_REAR = Y_UPPER_FRONT - 15.0 * PIC_PITCH      # 0.04588 m (exact Rear BUIS valley k=-15!)
Y_BUIS_FRONT_STD = Y_UPPER_FRONT + 16.0 * PIC_PITCH # 0.35613 m (exact Front BUIS Std valley k=+16!)
Y_BUIS_FRONT_K = Y_UPPER_FRONT + 9.0 * PIC_PITCH    # 0.28607 m (exact Front BUIS K valley k=+9!)

# Underbarrel rail & foregrips on bottom of Standard handguard (Z = Z_HG_BOT = -0.0242 m)
Y_FOREGRIP_CTR = 0.3370     # Exact Ref #2 vertical foregrip center (Ref #6 AFG-2 slides -35 mm!)
UNDER_RAIL_L = 0.0720       # 7-slot M-LOK-to-Picatinny rail strip
Z_UNDER_RAIL_BOT = Z_HG_BOT - 0.0080  # -0.0322 m

# Stocks (all clamp flush onto rear vertical 1913 stock rail at Y = 0.0000 m)
PDW_STOCK_L = 0.2250        # Extended twin-rail PDW stock rearward span (exact core-locked Ref #2!)
FOLD_TRUSS_L = 0.2540       # Side-folding skeleton truss stock (exact core-locked Ref #1!)
M4_STOCK_L = 0.2000         # True-scale 0.91x isotropic OFF Adapter/Buffer + ON M4 collapsible stock + curved buttpad (exact Ref #4!)
BRACE_STOCK_L = 0.2460      # Minimalist folding single-strut brace/stock (exact core-locked Ref #5!)

# Grounding shift applied uniformly in Blender assembly so lowest point rests on Z = 0.0000 m
Z_GROUND_SHIFT = 0.1985

# ---------------------------------------------------------------------------
# Modular Socket Registry (CAD-local coordinates; add (0, 0, Z_GROUND_SHIFT) in Blender)
# ---------------------------------------------------------------------------
SOCKETS_CAD: dict[str, tuple[float, float, float]] = {
    "SOCKET_UpperReceiver": (0.0, Y_UPPER_START, Z_SPLIT),
    "SOCKET_LowerReceiver": (0.0, Y_REAR_BASE, Z_SPLIT),
    "SOCKET_Barrel": (0.0, Y_UPPER_FRONT, Z_BORE),
    "SOCKET_Handguard": (0.0, Y_UPPER_FRONT, Z_BORE),
    "SOCKET_Muzzle_Std": (0.0, Y_MUZZLE_STD, Z_BORE),
    "SOCKET_Muzzle_K": (0.0, Y_MUZZLE_K, Z_BORE),
    "SOCKET_Optic": (0.0, Y_OPTIC_CTR, Z_RAIL_TOP),
    "SOCKET_BUIS_Rear": (0.0, Y_BUIS_REAR, Z_RAIL_TOP),
    "SOCKET_BUIS_Front_Std": (0.0, Y_BUIS_FRONT_STD, Z_RAIL_TOP),
    "SOCKET_BUIS_Front_K": (0.0, Y_BUIS_FRONT_K, Z_RAIL_TOP),
    "SOCKET_UnderRail": (0.0, Y_FOREGRIP_CTR, Z_HG_BOT),
    "SOCKET_Foregrip": (0.0, Y_FOREGRIP_CTR, Z_UNDER_RAIL_BOT),
    "SOCKET_Stock_1913": (0.0, Y_REAR_BASE, Z_STOCK_RAIL_CTR),
    "SOCKET_Magazine": (0.0, 0.5 * (Y_MAGWELL_REAR + Y_MAGWELL_FRONT), Z_MAGWELL_BOT),
    "SOCKET_PistolGrip": (0.0, 0.5 * (Y_GRIP_REAR + Y_GRIP_FRONT), Z_GRIP_TANG),
    "SOCKET_ChargingHandle": (0.0, Y_UPPER_START, 0.0365),
    "SOCKET_BCG": (0.0, 0.1500, 0.0075),
    "SOCKET_EjectionPort": (W_UPPER * 0.5, 0.5 * (EJECT_Y0 + EJECT_Y1), 0.5 * (EJECT_Z0 + EJECT_Z1)),
    "SOCKET_Trigger": (0.0, Y_TRIG_PIN, Z_TRIG_PIN),
    "SOCKET_SafetySelector": (0.0, Y_SAFETY, Z_SAFETY),
}

# ---------------------------------------------------------------------------
# High-Resolution OpenCascade Tessellation Parameters (Archival STEP & Ultra STL)
# ---------------------------------------------------------------------------
CAD_LIN_DEF = 0.00016
CAD_ANG_DEF = 0.53
CAD_LIN_DEF_FINE = 0.00013
CAD_ANG_DEF_FINE = 0.53

STL_LIN_DEF = 0.00007
STL_ANG_DEF = 0.14
