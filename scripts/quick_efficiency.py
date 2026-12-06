"""Driver's quick calculator: python -m scripts.quick_efficiency

Type the odometer readings and the fuel you bought; it prints km per liter and cost per km.
"""
from exceptions import ValidationError
from services.calculations import cost_per_km, km_per_liter


def ask_number(prompt):
    """Keep asking until the person types a positive number (while loop, break, continue)."""
    while True:
        text = input(prompt).strip()
        if text == "":
            continue
        try:
            value = float(text)
        except ValueError:
            print("Please type a number.")
            continue
        if value <= 0:
            print("The number must be greater than zero.")
            continue
        break
    return value


def main():
    start = ask_number("Odometer at last full tank (km): ")
    end = ask_number("Odometer at this full tank (km): ")
    liters = ask_number("Liters added now: ")
    price = ask_number("Price per liter (PHP): ")
    try:
        distance = end - start
        print(f"Distance: {distance:g} km")
        print(f"Fuel efficiency: {km_per_liter(distance, liters)} km/L")
        print(f"Fuel cost per km: PHP {cost_per_km(liters * price, distance)}")
    except ValidationError as exc:
        print(f"Cannot compute: {exc.message}")


if __name__ == "__main__":
    main()
