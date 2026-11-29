variable "config_path" {
  description = "The tool configuration: a directory of .yaml files, or one .yaml file holding every section. Null reads /etc/jaws/config when a platform's image has it, and otherwise stops the plan, as the foundation does; a caller passes JAWS_CONFIG (TF_VAR_config_path)."
  type        = string
  default     = null

  validation {
    condition     = var.config_path != null || local.in_image
    error_message = "No configuration: run in a platform's image, which holds /etc/jaws/config, or pass config_path (a caller's JAWS_CONFIG, as TF_VAR_config_path)."
  }
}
