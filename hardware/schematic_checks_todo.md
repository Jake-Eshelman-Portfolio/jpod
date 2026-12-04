# Errors and Loose Ends to be Culled Later

## Schematic

- [ ] Check transistor pinout and orientation.
- [ ] Double-check each pin in the pinmap file to ensure that it matches the schematic and PCB layout.
- [ ] Verify that the power supply section is correctly designed and that all components are rated appropriately.
    - [ ] Check typical operating voltages for components (absolute max/min)
- [ ] Ensure that all decoupling capacitors are placed correctly and have the right values (e.g., closeness to the power pins of ICs).
- [ ] Route or check that the jack input voltage spike is correctly handled via ESD protection. 
- [ ] Design block diagram for full power tracing
- [ ] 
- [ ] Decide test points (pins or via) to add (SPI bus, I2C, I2S power, etc.)
- [ ] Check all bus wirings
- [ ] In audio check that we probably need more caps on the XDD pins so that they all match with caps