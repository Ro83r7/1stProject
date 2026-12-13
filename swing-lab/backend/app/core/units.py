CM_PER_INCH = 2.54


def cm_to_inch(cm: float) -> float:
    return cm / CM_PER_INCH


def inch_to_cm(inch: float) -> float:
    return inch * CM_PER_INCH


def cm_to_feet_inches(cm: float) -> str:
    total = cm_to_inch(cm)
    feet = int(total // 12)
    inches = round(total - feet * 12)
    if inches == 12:
        feet, inches = feet + 1, 0
    return f"{feet}'{inches}\""
