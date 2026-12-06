; Local AI's installer visual layer. Include this file from [Setup] after the
; ordinary setup identity and installer paths have been declared.
;
; These images are derived only from Local AI's taskbar icon master. The large
; panel is 492 x 942, matching Inno Setup's fixed 164:314 welcome-image ratio
; at three-times DPI. Both images retain the icon's indigo field, rounded mark,
; white glyph, and gold detail without placing text over the artwork.
WizardStyle=modern windows11 excludelightcontrols hidebevels
WizardBackColor=#F7F7FA
WizardImageFile=wizard-local-ai.png
WizardSmallImageFile=wizard-local-ai-small.png
WizardSmallImageBackColor=#F7F7FA
