import keyboard
import openpyxl
import pyautogui

from engine import NotFound


def run(control, path, n1, n2, i3, colMax):
    n2 = n2 + 1

    workbook = openpyxl.load_workbook(path, data_only=True)

    sheet = workbook["Лист1"]

    control.wait_for_start()

    def o():
        pyautogui.click(1138, 528)
        control.sleep(0.5)
        pyautogui.click(258, 181)
        keyboard.press('enter')
        control.sleep(0.1)
        pyautogui.click(921, 519)
        control.sleep(0.1)
        keyboard.write(i3)
        control.sleep(0.1)
        keyboard.press('enter')
        control.sleep(0.1)
        pyautogui.click(1121, 689)

    for i2 in range(n1, n2):
        control.report(f"Квартира {i2}")
        pyautogui.click(1172, 345)
        control.sleep(0.1)
        pyautogui.click(980, 379)
        control.sleep(0.1)
        keyboard.write('План этажа')
        control.sleep(0.1)
        keyboard.press('enter')
        control.sleep(0.1)
        pyautogui.click(976, 406)
        control.sleep(0.1)
        keyboard.press('down')
        control.sleep(0.1)
        keyboard.press('enter')
        control.sleep(0.2)
        pyautogui.click(924, 435)
        control.sleep(0.1)

        found = False
        for i in range(1, colMax):
            cell_value = sheet.cell(row=i, column=3).value
            if cell_value == i2:
                found = True
                cell_valuer = sheet.cell(row=i, column=3).row
                cell_valuec = sheet.cell(row=i, column=3).column
                cell_valuec = cell_valuec - 1
                cell_value = sheet.cell(row=cell_valuer, column=cell_valuec).value
                while cell_value == None:
                    cell_valuer = cell_valuer - 1
                    cell_value = sheet.cell(row=cell_valuer, column=cell_valuec).value
                df = cell_value
        if not found:
            raise NotFound(f"Квартира {i2} не найдена в таблице. Проверьте номер и последнюю строку поиска.")
        df = str(df)

        keyboard.write(df)
        control.sleep(0.1)
        pyautogui.click(968, 463)
        control.sleep(0.1)
        keyboard.press('down')
        control.sleep(0.1)
        keyboard.press('enter')
        control.sleep(0.1)
        o()
