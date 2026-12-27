resource "oci_core_network_security_group" "backend" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.main.id
  display_name   = "reclaima-backend-nsg"
}

resource "oci_core_network_security_group_security_rule" "ssh" {
  network_security_group_id = oci_core_network_security_group.backend.id
  direction                 = "INGRESS"
  protocol                  = "6"
  source                    = var.ssh_allowed_cidr
  source_type               = "CIDR_BLOCK"
  description               = "SSH"

  tcp_options {
    destination_port_range {
      min = 22
      max = 22
    }
  }
}

# Used by another service on this VM, not by Reclaima. Imported so the code
# matches the live rules; its description stays as set in OCI.
import {
  to = oci_core_network_security_group_security_rule.other_service
  id = "networkSecurityGroups/${oci_core_network_security_group.backend.id}/securityRules/1CDC42"
}

resource "oci_core_network_security_group_security_rule" "other_service" {
  network_security_group_id = oci_core_network_security_group.backend.id
  direction                 = "INGRESS"
  protocol                  = "6"
  source                    = "0.0.0.0/0"
  source_type               = "CIDR_BLOCK"

  tcp_options {
    destination_port_range {
      min = 8444
      max = 8444
    }
  }

  lifecycle {
    ignore_changes = [description]
  }
}

resource "oci_core_network_security_group_security_rule" "egress_all" {
  network_security_group_id = oci_core_network_security_group.backend.id
  direction                 = "EGRESS"
  protocol                  = "all"
  destination               = "0.0.0.0/0"
  destination_type          = "CIDR_BLOCK"
  description               = "All outbound (AWS, Firebase, Infisical, Brave Search)"
}
