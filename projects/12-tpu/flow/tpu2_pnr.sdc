# Place and route only: signoff checks LibreLane's base.sdc as it is, so
# everything here asks for more than signoff does, never less.
source $::env(SCRIPTS_DIR)/base.sdc

# Hold on the inputs. At the slow corner the clock reaches the first
# registers about 7.5 ns after the clock pin, and the routed clock tree is
# about a fifth slower than the resizer estimates before routing: 1.5 ns
# there, and the input paths came out 1.2 ns short of hold with a 1 ns
# allowance. Inputs can change 3 ns earlier here than in base.sdc, so their
# hold buffers leave room for that. No input path is among the 1,000 worst
# for setup at the slow corner, so they can pay for the buffers.
set_input_delay -min [expr {$input_delay_value - 3.0}] -clock $clocks $all_inputs_wo_clk_rst

# Slew and capacitance. The resizer checks them at the command corner, which
# would otherwise be whichever corner happens to be defined first (a typical
# one). The weak cells' slews are worst at the slow corner, so check there.
# STA steps that look at one corner at a time set their own.
if {![info exists ::env(_CURRENT_CORNER_NAME)]
    && [namespace which -command lln::set_sta_cmd_corner] ne ""
    && ![catch {sta::find_corner max_ss_100C_1v60} c] && $c ne "NULL" && $c ne ""} {
    puts "\[INFO] Command corner: max_ss_100C_1v60"
    lln::set_sta_cmd_corner max_ss_100C_1v60
}
