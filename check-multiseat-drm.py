#!/usr/bin/env python3
"""
Homologador de GPU para Arquitetura Multiseat via DRM Lease (wlroots/labwc).
Verifica Drivers KMS, CRTCs, Conectores Lógicos vs. Físicos, Universal Planes (Primary)
e IOCTLs de DRM Lease.
Usa apenas a biblioteca padrão do Python (sem dependências externas).
"""

import ctypes
import errno
import fcntl
import glob
import os
import sys

# --- Constantes IOCTL do Kernel Linux (drm.h / drm_mode.h) ---
DRM_IOCTL_BASE = ord('d')

def _IOC(dir_, type_, nr, size):
    return (dir_ << 30) | (size << 16) | (type_ << 8) | nr

def _IOW(type_, nr, size):
    return _IOC(1, type_, nr, size)

def _IOWR(type_, nr, size):
    return _IOC(3, type_, nr, size)

# Capabilities do cliente DRM
DRM_CLIENT_CAP_UNIVERSAL_PLANES = 2
DRM_CLIENT_CAP_ATOMIC = 3

# IOCTLs principais
DRM_IOCTL_SET_CLIENT_CAP = _IOW(DRM_IOCTL_BASE, 0x0D, 16)
DRM_IOCTL_MODE_GETRESOURCES = _IOWR(DRM_IOCTL_BASE, 0xA0, 64)
DRM_IOCTL_MODE_GETCONNECTOR = _IOWR(DRM_IOCTL_BASE, 0xA7, 80)
DRM_IOCTL_MODE_GETENCODER = _IOWR(DRM_IOCTL_BASE, 0xA6, 20)
DRM_IOCTL_MODE_GETPLANERESOURCES = _IOWR(DRM_IOCTL_BASE, 0xB5, 16)
DRM_IOCTL_MODE_GETPLANE = _IOWR(DRM_IOCTL_BASE, 0xB6, 32)
DRM_IOCTL_MODE_OBJ_GETPROPERTIES = _IOWR(DRM_IOCTL_BASE, 0xB9, 32)
DRM_IOCTL_MODE_GETPROPERTY = _IOWR(DRM_IOCTL_BASE, 0xAA, 64)
DRM_IOCTL_MODE_LIST_LESSEES = _IOWR(DRM_IOCTL_BASE, 0xC8, 16)

CONNECTOR_TYPES = {
    0: "Unknown", 1: "VGA", 2: "DVI-I", 3: "DVI-D", 4: "DVI-A",
    5: "Composite", 6: "SVIDEO", 7: "LVDS", 8: "Component", 9: "9PinDIN",
    10: "DisplayPort", 11: "HDMI-A", 12: "HDMI-B", 13: "TV", 14: "eDP",
    15: "Virtual", 16: "DSI", 17: "DPI", 18: "Writeback", 19: "SPI", 20: "USB"
}

CONNECTOR_STATUS = {1: "Connected", 2: "Disconnected", 3: "Unknown"}
PLANE_TYPES = {0: "Overlay", 1: "Primary", 2: "Cursor"}


# --- Estruturas C para ctypes ---
class DrmSetClientCap(ctypes.Structure):
    _fields_ = [("capability", ctypes.c_uint64), ("value", ctypes.c_uint64)]

class DrmModeCardRes(ctypes.Structure):
    _fields_ = [
        ("fb_id_ptr", ctypes.c_uint64),
        ("crtc_id_ptr", ctypes.c_uint64),
        ("connector_id_ptr", ctypes.c_uint64),
        ("encoder_id_ptr", ctypes.c_uint64),
        ("count_fbs", ctypes.c_uint32),
        ("count_crtcs", ctypes.c_uint32),
        ("count_connectors", ctypes.c_uint32),
        ("count_encoders", ctypes.c_uint32),
        ("min_width", ctypes.c_uint32),
        ("max_width", ctypes.c_uint32),
        ("min_height", ctypes.c_uint32),
        ("max_height", ctypes.c_uint32),
    ]

class DrmModeGetConnector(ctypes.Structure):
    _fields_ = [
        ("encoders_ptr", ctypes.c_uint64),
        ("modes_ptr", ctypes.c_uint64),
        ("props_ptr", ctypes.c_uint64),
        ("prop_values_ptr", ctypes.c_uint64),
        ("count_modes", ctypes.c_uint32),
        ("count_props", ctypes.c_uint32),
        ("count_encoders", ctypes.c_uint32),
        ("encoder_id", ctypes.c_uint32),
        ("connector_id", ctypes.c_uint32),
        ("connector_type", ctypes.c_uint32),
        ("connector_type_id", ctypes.c_uint32),
        ("connection", ctypes.c_uint32),
        ("mm_width", ctypes.c_uint32),
        ("mm_height", ctypes.c_uint32),
        ("subpixel", ctypes.c_uint32),
        ("pad", ctypes.c_uint32),
    ]

class DrmModeGetEncoder(ctypes.Structure):
    _fields_ = [
        ("encoder_id", ctypes.c_uint32),
        ("encoder_type", ctypes.c_uint32),
        ("crtc_id", ctypes.c_uint32),
        ("possible_crtcs", ctypes.c_uint32),
        ("possible_clones", ctypes.c_uint32),
    ]

class DrmModeGetPlaneRes(ctypes.Structure):
    _fields_ = [
        ("plane_id_ptr", ctypes.c_uint64),
        ("count_planes", ctypes.c_uint32),
        ("pad", ctypes.c_uint32),
    ]

class DrmModeGetPlane(ctypes.Structure):
    _fields_ = [
        ("plane_id", ctypes.c_uint32),
        ("crtc_id", ctypes.c_uint32),
        ("fb_id", ctypes.c_uint32),
        ("possible_crtcs", ctypes.c_uint32),
        ("gamma_size", ctypes.c_uint32),
        ("count_format_types", ctypes.c_uint32),
        ("format_type_ptr", ctypes.c_uint64),
    ]

class DrmModeObjGetProperties(ctypes.Structure):
    _fields_ = [
        ("props_ptr", ctypes.c_uint64),
        ("prop_values_ptr", ctypes.c_uint64),
        ("count_props", ctypes.c_uint32),
        ("obj_id", ctypes.c_uint32),
        ("obj_type", ctypes.c_uint32),
        ("pad", ctypes.c_uint32),
    ]

class DrmModeGetProperty(ctypes.Structure):
    _fields_ = [
        ("values_ptr", ctypes.c_uint64),
        ("enum_blob_ptr", ctypes.c_uint64),
        ("prop_id", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("name", ctypes.c_char * 32),
        ("count_values", ctypes.c_uint32),
        ("count_enum_blobs", ctypes.c_uint32),
    ]

class DrmModeListLessees(ctypes.Structure):
    _fields_ = [
        ("count_lessees", ctypes.c_uint32),
        ("pad", ctypes.c_uint32),
        ("lessees_ptr", ctypes.c_uint64),
    ]


def get_driver_info(card_name):
    sys_path = f"/sys/class/drm/{card_name}"
    driver_link = os.path.join(sys_path, "device", "driver")
    device_link = os.path.join(sys_path, "device")
    driver = os.path.basename(os.path.realpath(driver_link)) if os.path.exists(driver_link) else "desconhecido"
    pci_slot = os.path.basename(os.path.realpath(device_link)) if os.path.exists(device_link) else "desconhecido"
    return driver, pci_slot


def get_plane_type(fd, plane_id):
    obj_props = DrmModeObjGetProperties(obj_id=plane_id, obj_type=0xEEEEEEEE)
    fcntl.ioctl(fd, DRM_IOCTL_MODE_OBJ_GETPROPERTIES, obj_props)
    if obj_props.count_props == 0:
        return "Desconhecido"

    props = (ctypes.c_uint32 * obj_props.count_props)()
    vals = (ctypes.c_uint64 * obj_props.count_props)()
    obj_props.props_ptr = ctypes.addressof(props)
    obj_props.prop_values_ptr = ctypes.addressof(vals)
    fcntl.ioctl(fd, DRM_IOCTL_MODE_OBJ_GETPROPERTIES, obj_props)

    for i in range(obj_props.count_props):
        prop = DrmModeGetProperty(prop_id=props[i])
        fcntl.ioctl(fd, DRM_IOCTL_MODE_GETPROPERTY, prop)
        if prop.name.decode("utf-8", errors="ignore") == "type":
            return PLANE_TYPES.get(vals[i], f"Tipo({vals[i]})")
    return "Desconhecido"


def inspect_card(card_path):
    card_name = os.path.basename(card_path)
    driver, pci_slot = get_driver_info(card_name)

    print("=" * 76)
    print(f"DISPOSITIVO: {card_path} | PCI: {pci_slot} | DRIVER: {driver}")
    print("=" * 76)

    if driver in ("simple-framebuffer", "efi-framebuffer", "vesafb", "desconhecido"):
        print("[FALHA CRÍTICA] Driver genérico sem KMS completo. Multiseat via DRM Lease impossível.\n")
        return

    try:
        fd = os.open(card_path, os.O_RDWR | os.O_CLOEXEC)
    except PermissionError:
        print("[ERRO] Permissão negada. Execute com 'sudo' ou usuário no grupo 'video'.\n")
        return
    except OSError as e:
        print(f"[ERRO] Não foi possível abrir {card_path}: {e}\n")
        return

    try:
        # 1. Ativa Universal Planes (essencial para contar Primary planes)
        cap_planes = DrmSetClientCap(capability=DRM_CLIENT_CAP_UNIVERSAL_PLANES, value=1)
        has_universal_planes = True
        try:
            fcntl.ioctl(fd, DRM_IOCTL_SET_CLIENT_CAP, cap_planes)
        except OSError:
            has_universal_planes = False

        # Verifica suporte a Atomic Modesetting (informativo)
        cap_atomic = DrmSetClientCap(capability=DRM_CLIENT_CAP_ATOMIC, value=1)
        has_atomic = True
        try:
            fcntl.ioctl(fd, DRM_IOCTL_SET_CLIENT_CAP, cap_atomic)
        except OSError:
            has_atomic = False

        # 2. Obtém Recursos KMS (CRTCs, Connectors, Encoders)
        res = DrmModeCardRes()
        fcntl.ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, res)

        crtcs = (ctypes.c_uint32 * res.count_crtcs)()
        connectors = (ctypes.c_uint32 * res.count_connectors)()
        encoders = (ctypes.c_uint32 * res.count_encoders)()
        fbs = (ctypes.c_uint32 * res.count_fbs)()

        res.crtc_id_ptr = ctypes.addressof(crtcs)
        res.connector_id_ptr = ctypes.addressof(connectors)
        res.encoder_id_ptr = ctypes.addressof(encoders)
        res.fb_id_ptr = ctypes.addressof(fbs)
        fcntl.ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, res)

        print(f"• Atomic Modesetting : {'Sim (Moderno)' if has_atomic else 'Não (KMS Legado - ainda compatível com patch wlroots)'}")
        print(f"• CRTCs Disponíveis  : {res.count_crtcs} (IDs: {list(crtcs)}) -> Limite físico de fluxos simultâneos")

        # 3. Inspeciona Conectores Lógicos vs. Conectados
        print("\n[CONECTORES DRM EXPOSTOS PELO CONTROLADOR E ROTEAMENTO DE CRTC]")
        print("  (Nota: O kernel lista todas as portas lógicas/DDI/MST suportadas pelo silício")
        print("   da GPU, mesmo que a placa-mãe/PCB possua menos saídas físicas soldadas.)")

        connected_connectors = []
        routable_connectors = []

        for conn_id in connectors:
            conn = DrmModeGetConnector(connector_id=conn_id)
            fcntl.ioctl(fd, DRM_IOCTL_MODE_GETCONNECTOR, conn)

            conn_encs = (ctypes.c_uint32 * conn.count_encoders)()
            conn.encoders_ptr = ctypes.addressof(conn_encs)
            conn.count_modes = 0
            conn.count_props = 0
            fcntl.ioctl(fd, DRM_IOCTL_MODE_GETCONNECTOR, conn)

            c_type = CONNECTOR_TYPES.get(conn.connector_type, f"Type-{conn.connector_type}")
            c_name = f"{c_type}-{conn.connector_type_id}"
            c_stat = CONNECTOR_STATUS.get(conn.connection, "Unknown")

            possible_mask = 0
            for enc_id in conn_encs:
                enc = DrmModeGetEncoder(encoder_id=enc_id)
                fcntl.ioctl(fd, DRM_IOCTL_MODE_GETENCODER, enc)
                possible_mask |= enc.possible_crtcs

            crtc_indices = [i for i in range(res.count_crtcs) if (possible_mask & (1 << i))]
            if possible_mask > 0:
                routable_connectors.append((c_name, c_stat, possible_mask, crtc_indices))
                if conn.connection == 1:
                    connected_connectors.append((c_name, c_stat, possible_mask, crtc_indices))

            marker = " <-- ATIVO" if conn.connection == 1 else ""
            print(f"  - {c_name:<15} | Status: {c_stat:<12} | possible_crtcs: 0x{possible_mask:x} (CRTCs índice {crtc_indices}){marker}")

        # 4. Inspeciona Planes (Primary, Overlay, Cursor)
        plane_res = DrmModeGetPlaneRes()
        fcntl.ioctl(fd, DRM_IOCTL_MODE_GETPLANERESOURCES, plane_res)
        planes = (ctypes.c_uint32 * plane_res.count_planes)()
        plane_res.plane_id_ptr = ctypes.addressof(planes)
        fcntl.ioctl(fd, DRM_IOCTL_MODE_GETPLANERESOURCES, plane_res)

        primary_planes = []
        other_planes = 0
        for p_id in planes:
            p_info = DrmModeGetPlane(plane_id=p_id)
            fcntl.ioctl(fd, DRM_IOCTL_MODE_GETPLANE, p_info)
            p_type = get_plane_type(fd, p_id) if has_universal_planes else "Desconhecido"
            if p_type == "Primary":
                primary_planes.append((p_id, p_info.possible_crtcs))
            else:
                other_planes += 1

        print("\n[PLANOS DE RENDERIZAÇÃO (PLANES)]")
        print(f"  - Planes Primary   : {len(primary_planes)} (Necessário >= 2 para dualseat)")
        for pid, pmask in primary_planes:
            p_crtcs = [i for i in range(res.count_crtcs) if (pmask & (1 << i))]
            print(f"    * Plane ID {pid:<4} -> atrelado aos CRTCs índice {p_crtcs}")
        print(f"  - Planes Overlay/Cursor: {other_planes}")

        # 5. Testa IOCTL de DRM Lease
        print("\n[TESTE DE IOCTL DRM LEASE]")
        lease_test = DrmModeListLessees()
        try:
            fcntl.ioctl(fd, DRM_IOCTL_MODE_LIST_LESSEES, lease_test)
            lease_status = "OK"
            print("  - Suporte Kernel DRM Lease: CONFIRMADO (IOCTL respondendo normalmente).")
        except OSError as e:
            if e.errno in (errno.EACCES, errno.EPERM):
                lease_status = "OK_MASTER_BUSY"
                print("  - Suporte Kernel DRM Lease: CONFIRMADO (IOCTL válido; outro compositor detém o DRM Master no momento).")
            else:
                lease_status = "FAIL"
                print(f"  - Suporte Kernel DRM Lease: FALHOU ({e}).")

        # 6. Veredito Final de Homologação
        print("\n[VEREDITO DE HOMOLOGAÇÃO DUALSEAT]")
        checks = []
        checks.append(("CRTCs >= 2", res.count_crtcs >= 2, f"Encontrados: {res.count_crtcs}"))
        checks.append(("Planes Primary >= 2", len(primary_planes) >= 2, f"Encontrados: {len(primary_planes)}"))
        checks.append((
            "Conectores Lógicos >= 2",
            len(routable_connectors) >= 2,
            f"Expostos: {len(routable_connectors)} | Conectados agora: {len(connected_connectors)}"
        ))
        checks.append(("IOCTL DRM Lease", lease_status in ("OK", "OK_MASTER_BUSY"), lease_status))

        # Verifica roteamento independente priorizando conectores ativos (Connected)
        target_pool = connected_connectors if len(connected_connectors) >= 2 else routable_connectors
        independent_routing = False
        for i in range(len(target_pool)):
            for j in range(i + 1, len(target_pool)):
                m1 = target_pool[i][2]
                m2 = target_pool[j][2]
                if bin(m1 | m2).count("1") >= 2:
                    independent_routing = True
                    break

        routing_note = (
            f"Validado entre as {len(connected_connectors)} saídas ativas"
            if len(connected_connectors) >= 2
            else "Validado entre conectores lógicos (conecte 2º monitor para teste físico)"
        )
        checks.append(("Roteamento Independente", independent_routing, routing_note))

        all_passed = all(c[1] for c in checks)
        for label, passed, detail in checks:
            mark = "[PASS]" if passed else "[FAIL]"
            print(f"  {mark} {label:<25} ({detail})")

        if all_passed:
            max_silicon_seats = min(res.count_crtcs, len(primary_planes), len(routable_connectors))
            active_names = [c[0] for c in connected_connectors]
            print(f"\n>>> RESULTADO: APROVADA! Capacidade do controlador: até {max_silicon_seats} assentos simultâneos (limitado pelos {res.count_crtcs} CRTCs e saídas físicas da placa-mãe).")
            if len(connected_connectors) >= 2:
                print(f"    Pronta para uso imediato com {len(connected_connectors)} monitores conectados ({', '.join(active_names)}).")
            else:
                print(f"    Aviso: Apenas {len(connected_connectors)} monitor conectado fisicamente agora; conecte o 2º monitor para subir o seat1.")
        else:
            print("\n>>> RESULTADO: REPROVADA para multiseat em GPU única (não atende aos requisitos mínimos acima).")
        print()

    finally:
        os.close(fd)


def main():
    cards = sorted(glob.glob("/dev/dri/card[0-9]*"))
    if not cards:
        print("Nenhum dispositivo /dev/dri/card* encontrado neste sistema.")
        sys.exit(1)

    for card in cards:
        inspect_card(card)


if __name__ == "__main__":
    main()
